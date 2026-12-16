import ssl
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.engine import make_url
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from app.core.config import Settings, settings
from app.core.upload_limit import UploadBodyLimitMiddleware
from app.main import _validate_ai_config
from app.schemas.resume import ATSFeedbackResponse, BulletOptimizationResponse, ResumeSchema
from app.services.chunker import chunk_text
from app.services.embeddings import EmbeddingsService


def _settings(**overrides):
    values = {
        "SECRET_KEY": "x" * 32,
        "POSTGRES_PASSWORD": "test-password",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_settings_ignore_unrelated_debug_environment(monkeypatch):
    monkeypatch.setenv("DEBUG", "release")
    monkeypatch.delenv("HIRING_DEBUG", raising=False)
    assert _settings().DEBUG is False


def test_groq_is_the_default_text_generation_provider():
    assert _settings().LLM_PROVIDER == "groq"


def test_missing_ai_configuration_fails_startup_validation():
    with patch.object(settings, "MOCK_AI", False), \
         patch.object(settings, "LLM_PROVIDER", "gemini"), \
         patch.object(settings, "EMBEDDING_PROVIDER", "gemini"), \
         patch.object(settings, "GEMINI_API_KEY", None):
        with pytest.raises(RuntimeError, match="Invalid AI configuration"):
            _validate_ai_config()


def test_openrouter_and_fastembed_startup_validation_needs_no_gemini_key():
    with patch.object(settings, "MOCK_AI", False), \
         patch.object(settings, "LLM_PROVIDER", "openrouter"), \
         patch.object(settings, "EMBEDDING_PROVIDER", "fastembed"), \
         patch.object(settings, "OPENROUTER_API_KEY", "sk-or-v1-valid-test-key"), \
         patch.object(settings, "GEMINI_API_KEY", None), \
         patch.object(settings, "GROQ_API_KEY", None), \
         patch("app.main.importlib.util.find_spec", return_value=object()):
        _validate_ai_config()


def test_missing_fastembed_package_fails_startup_validation():
    with patch.object(settings, "MOCK_AI", False), \
         patch.object(settings, "LLM_PROVIDER", "openrouter"), \
         patch.object(settings, "EMBEDDING_PROVIDER", "fastembed"), \
         patch.object(settings, "OPENROUTER_API_KEY", "sk-or-v1-valid-test-key"), \
         patch("app.main.importlib.util.find_spec", return_value=None):
        with pytest.raises(RuntimeError, match="fastembed"):
            _validate_ai_config()


def test_openrouter_embeddings_startup_validation_requires_openrouter_key():
    with patch.object(settings, "MOCK_AI", False), \
         patch.object(settings, "LLM_PROVIDER", "openrouter"), \
         patch.object(settings, "EMBEDDING_PROVIDER", "openrouter"), \
         patch.object(settings, "OPENROUTER_API_KEY", None):
        with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
            _validate_ai_config()


def test_database_url_encodes_reserved_password_characters():
    configured = _settings(POSTGRES_PASSWORD="long-p@ss:/word")
    parsed = make_url(configured.database_url)
    assert parsed.password == "long-p@ss:/word"
    assert parsed.host == "localhost"
    assert parsed.port == 5435


def test_neon_database_url_uses_asyncpg_and_verified_tls():
    configured = _settings(
        DATABASE_URL=(
            "postgresql://user:secret@ep-example-pooler.us-east-2.aws.neon.tech/"
            "neondb?sslmode=require&channel_binding=require"
        ),
        POSTGRES_PASSWORD=None,
    )

    parsed = make_url(configured.database_url)
    assert parsed.drivername == "postgresql+asyncpg"
    assert "sslmode" not in parsed.query
    assert "channel_binding" not in parsed.query
    assert isinstance(configured.database_connect_args["ssl"], ssl.SSLContext)


def test_postgres_scheme_database_url_is_supported():
    configured = _settings(
        DATABASE_URL="postgres://user:secret@db.example.com:5432/appdb?sslmode=require",
        POSTGRES_PASSWORD=None,
    )

    parsed = make_url(configured.database_url)
    assert parsed.drivername == "postgresql+asyncpg"
    assert "sslmode" not in parsed.query
    assert isinstance(configured.database_connect_args["ssl"], ssl.SSLContext)


def test_qdrant_cloud_url_requires_api_key():
    with pytest.raises(ValidationError, match="QDRANT_API_KEY"):
        _settings(QDRANT_URL="https://example.cloud.qdrant.io")


def test_resume_schema_rejects_malformed_nested_values():
    with pytest.raises(ValidationError):
        ResumeSchema.model_validate({"name": "Alice", "contact": "not-an-object"})


def test_ats_score_is_bounded():
    payload = {
        "score": 999,
        "formatting_feedback": "x",
        "skills_feedback": "x",
        "completeness_feedback": "x",
        "suggestions": [],
    }
    with pytest.raises(ValidationError):
        ATSFeedbackResponse.model_validate(payload)


def test_bullet_optimizer_requires_exactly_three_variations():
    with pytest.raises(ValidationError):
        BulletOptimizationResponse.model_validate({
            "original_bullet": "Built APIs",
            "optimized_variations": [],
        })


def test_chunker_never_exceeds_requested_size():
    chunks = chunk_text("abcdefgh\n\nijklmnop", chunk_size=10, chunk_overlap=3)
    assert chunks
    assert all(len(chunk) <= 10 for chunk in chunks)


@pytest.mark.asyncio
async def test_embedding_batch_rejects_excessive_fanout():
    with patch.object(settings, "MOCK_AI", True), patch.object(settings, "MAX_EMBEDDING_CHUNKS", 2):
        service = EmbeddingsService()
        with pytest.raises(ValueError, match="chunk limit"):
            await service.generate_embeddings_batch(["one", "two", "three"])


def test_upload_body_limit_runs_before_endpoint_parsing():
    called = False

    async def upload_endpoint(request):
        nonlocal called
        called = True
        await request.form()
        return PlainTextResponse("ok")

    test_app = Starlette(routes=[
        Route("/api/v1/resumes/upload", upload_endpoint, methods=["POST"]),
    ])
    test_app.add_middleware(UploadBodyLimitMiddleware, max_file_bytes=16)

    with TestClient(test_app) as client:
        response = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("oversized.pdf", b"x" * 70_000, "application/pdf")},
        )

    assert response.status_code == 413
    assert called is False
