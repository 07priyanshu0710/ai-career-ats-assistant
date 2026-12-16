from unittest.mock import AsyncMock, MagicMock, patch
import fitz
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.core.ai.providers.mock import MockProvider
from tests.test_security import _register_and_login


def _create_sample_pdf_bytes(text="Jane Doe - Software Engineer"):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    pdf_bytes = doc.write()
    doc.close()
    return pdf_bytes


@patch("app.api.endpoints.resumes.get_llm_provider")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
def test_bullet_optimizer_validation(mock_embeddings_cls, mock_vector_db_cls, mock_get_llm):
    """Empty bullet point string must return HTTP 400 Bad Request."""
    mock_get_llm.return_value = MockProvider()
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts])
    mock_embeddings_cls.return_value = mock_embeddings

    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    with TestClient(app) as client:
        token = _register_and_login(client, "bullet-user-1@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}

        pdf_bytes = _create_sample_pdf_bytes("Jane Doe Resume")
        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            headers=headers
        )
        assert upload_resp.status_code == 201
        resume_id = upload_resp.json()["id"]

        # Send empty bullet point
        resp = client.post(
            f"/api/v1/resumes/{resume_id}/optimize-bullet",
            json={"bullet_point": "   "},
            headers=headers
        )
        assert resp.status_code == 400
        assert "must not be empty" in resp.json()["detail"]


@patch("app.api.endpoints.resumes.get_llm_provider")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
def test_bullet_optimizer_success(mock_embeddings_cls, mock_vector_db_cls, mock_get_llm):
    """Valid bullet point optimization returns 3 variations with STAR and Metric structures."""
    mock_get_llm.return_value = MockProvider()
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts])
    mock_embeddings_cls.return_value = mock_embeddings

    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    with TestClient(app) as client:
        token = _register_and_login(client, "bullet-user-2@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}

        pdf_bytes = _create_sample_pdf_bytes("Jane Doe Resume Developer")
        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("sample2.pdf", pdf_bytes, "application/pdf")},
            headers=headers
        )
        assert upload_resp.status_code == 201
        resume_id = upload_resp.json()["id"]

        resp = client.post(
            f"/api/v1/resumes/{resume_id}/optimize-bullet",
            json={
                "bullet_point": "Built backend APIs using FastAPI and PostgreSQL.",
                "target_job_description": "Senior Python Engineer experienced in high-performance APIs and PostgreSQL query optimization."
            },
            headers=headers
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["original_bullet"] == "Built backend APIs using FastAPI and PostgreSQL."
        assert len(data["optimized_variations"]) == 3
        for item in data["optimized_variations"]:
            assert "type" in item
            assert "rewritten_bullet" in item
            assert "improvement_explanation" in item


@patch("app.api.endpoints.resumes.get_llm_provider")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
def test_bullet_optimizer_authorization_protection(mock_embeddings_cls, mock_vector_db_cls, mock_get_llm):
    """Candidates cannot optimize bullets for resumes owned by another user."""
    mock_get_llm.return_value = MockProvider()
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts])
    mock_embeddings_cls.return_value = mock_embeddings

    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    with TestClient(app) as client:
        token1 = _register_and_login(client, "user-a@example.com", "pass12345")
        token2 = _register_and_login(client, "user-b@example.com", "pass12345")

        pdf_bytes = _create_sample_pdf_bytes("User A Candidate Resume")
        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("usera.pdf", pdf_bytes, "application/pdf")},
            headers={"Authorization": f"Bearer {token1}"}
        )
        assert upload_resp.status_code == 201
        resume_id = upload_resp.json()["id"]

        # User B attempts to call bullet optimizer on User A's resume
        forbidden_resp = client.post(
            f"/api/v1/resumes/{resume_id}/optimize-bullet",
            json={"bullet_point": "Created microservices in Python."},
            headers={"Authorization": f"Bearer {token2}"}
        )
        assert forbidden_resp.status_code == 403
