import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import fitz
from fastapi.testclient import TestClient

from app.core.ai.providers.mock import MockProvider
from app.core.config import settings
from app.main import app
from tests.test_security import _register_and_login


def _make_pdf(text: str = "Alice Engineer - Python FastAPI Docker") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    pdf_bytes = doc.write()
    doc.close()
    return pdf_bytes


@patch("app.api.endpoints.resumes.ATSService")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
@patch("app.api.endpoints.resumes.get_llm_provider")
def test_combined_upload_persists_ats_and_saves_second_llm_call(
    mock_get_llm, mock_embeddings_cls, mock_vector_db_cls, mock_ats_cls
):
    mock_get_llm.return_value = MockProvider()
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(
        side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
    )
    mock_embeddings_cls.return_value = mock_embeddings
    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    with TestClient(app) as client:
        token = _register_and_login(client, f"combo-{uuid.uuid4()}@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}

        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("combo.pdf", _make_pdf(), "application/pdf")},
            headers=headers,
        )
        assert upload_resp.status_code == 201
        body = upload_resp.json()
        assert body["has_ats_feedback"] is True
        assert body["ats_feedback"]["score"] == 85.0
        resume_id = body["id"]

        detail_resp = client.get(f"/api/v1/resumes/{resume_id}", headers=headers)
        assert detail_resp.status_code == 200
        assert detail_resp.json()["ats_feedback"]["score"] == 85.0

        # Requesting ATS feedback must return the persisted DB record (0 ATSService calls)
        ats_resp = client.post(f"/api/v1/resumes/{resume_id}/ats-feedback", headers=headers)
        assert ats_resp.status_code == 200
        assert ats_resp.json()["score"] == 85.0
        mock_ats_cls.assert_not_called()


@patch("app.api.endpoints.resumes.ATSService")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
@patch("app.api.endpoints.resumes.get_llm_provider")
def test_lazy_ats_persists_to_postgres_after_first_request(
    mock_get_llm, mock_embeddings_cls, mock_vector_db_cls, mock_ats_cls
):
    mock_provider = AsyncMock()
    mock_provider.generate.return_value = json.dumps({
        "name": "Lazy User",
        "contact": {"email": "lazy@example.com"},
        "education": [],
        "experience": [],
        "skills": {"hard_skills": ["Python"], "soft_skills": []},
    })
    mock_get_llm.return_value = mock_provider

    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(
        side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
    )
    mock_embeddings_cls.return_value = mock_embeddings
    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    mock_ats = MagicMock()
    mock_ats.generate_ats_feedback = AsyncMock(return_value={
        "score": 88.0,
        "formatting_feedback": "Clean layout.",
        "skills_feedback": "Good Python coverage.",
        "completeness_feedback": "Complete contact info.",
        "suggestions": ["Add metrics."],
    })
    mock_ats_cls.return_value = mock_ats

    with TestClient(app) as client:
        token = _register_and_login(client, f"lazy-{uuid.uuid4()}@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}

        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("lazy.pdf", _make_pdf(), "application/pdf")},
            headers=headers,
        )
        assert upload_resp.status_code == 201
        resume_id = upload_resp.json()["id"]

        first = client.post(f"/api/v1/resumes/{resume_id}/ats-feedback", headers=headers)
        assert first.status_code == 200
        assert first.json()["score"] == 88.0

        second = client.post(f"/api/v1/resumes/{resume_id}/ats-feedback", headers=headers)
        assert second.status_code == 200
        assert second.json()["score"] == 88.0
        mock_ats.generate_ats_feedback.assert_awaited_once()


@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
@patch("app.api.endpoints.resumes.get_llm_provider")
def test_batch_bullet_optimizer_and_batch_jd_match(
    mock_get_llm, mock_embeddings_cls, mock_vector_db_cls
):
    mock_provider = MockProvider()
    mock_get_llm.return_value = mock_provider

    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(
        side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
    )
    mock_embeddings_cls.return_value = mock_embeddings
    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    with TestClient(app) as client:
        owner_token = _register_and_login(client, f"batch-owner-{uuid.uuid4()}@example.com", "pass12345")
        other_token = _register_and_login(client, f"batch-other-{uuid.uuid4()}@example.com", "pass12345")
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        other_headers = {"Authorization": f"Bearer {other_token}"}

        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("batch.pdf", _make_pdf(), "application/pdf")},
            headers=owner_headers,
        )
        assert upload_resp.status_code == 201
        resume_id = upload_resp.json()["id"]

        bullets_resp = client.post(
            f"/api/v1/resumes/{resume_id}/optimize-bullets",
            json={
                "bullet_points": [
                    "Built FastAPI microservices.",
                    "Improved PostgreSQL query performance.",
                    "Deployed containerized APIs.",
                ],
                "target_job_description": "Backend Python Engineer",
            },
            headers=owner_headers,
        )
        assert bullets_resp.status_code == 200
        bullet_results = bullets_resp.json()["results"]
        assert len(bullet_results) == 3
        assert all(len(item["optimized_variations"]) == 3 for item in bullet_results)

        jds_resp = client.post(
            f"/api/v1/resumes/{resume_id}/match-jds",
            json={
                "job_descriptions": [
                    "Senior Python FastAPI Engineer",
                    "Backend PostgreSQL Developer",
                    "React Frontend Engineer",
                ]
            },
            headers=owner_headers,
        )
        assert jds_resp.status_code == 200
        jd_results = jds_resp.json()["results"]
        assert len(jd_results) == 3
        assert jd_results[0]["match_score"] == 75.0

        # Ownership enforcement applies to batch routes too
        forbidden = client.post(
            f"/api/v1/resumes/{resume_id}/match-jds",
            json={"job_descriptions": ["Python Engineer"]},
            headers=other_headers,
        )
        assert forbidden.status_code == 403


@patch("app.api.endpoints.resumes.app_graph")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
@patch("app.api.endpoints.resumes.get_llm_provider")
def test_single_jd_match_uses_cache_and_respects_daily_quota(
    mock_get_llm, mock_embeddings_cls, mock_vector_db_cls, mock_graph
):
    mock_get_llm.return_value = MockProvider()
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(
        side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
    )
    mock_embeddings_cls.return_value = mock_embeddings
    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db
    mock_graph.ainvoke = AsyncMock(return_value={
        "match_score": 81.0,
        "evaluation_reasoning": "Strong Python and FastAPI background.",
    })

    with TestClient(app) as client, \
         patch.object(settings, "AI_DAILY_USER_LIMIT", 2), \
         patch.object(settings, "AI_DAILY_GLOBAL_LIMIT", 10):
        token = _register_and_login(client, f"quota-{uuid.uuid4()}@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}

        # Consumes 1 daily call
        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("quota.pdf", _make_pdf(), "application/pdf")},
            headers=headers,
        )
        assert upload_resp.status_code == 201
        resume_id = upload_resp.json()["id"]

        # Consumes 2nd daily call
        jd_1 = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "Python FastAPI Developer"},
            headers=headers,
        )
        assert jd_1.status_code == 200

        # Identical JD hits cache: 0 extra graph calls and 0 quota consumed
        jd_1_repeat = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "Python FastAPI Developer"},
            headers=headers,
        )
        assert jd_1_repeat.status_code == 200
        mock_graph.ainvoke.assert_awaited_once()

        # New uncached JD exceeds AI_DAILY_USER_LIMIT=2
        jd_2 = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "Kubernetes SRE"},
            headers=headers,
        )
        assert jd_2.status_code == 429
