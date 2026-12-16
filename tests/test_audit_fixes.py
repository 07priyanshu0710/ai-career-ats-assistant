import json
from types import SimpleNamespace
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import fitz
import pytest
from fastapi.testclient import TestClient

from app.agents.workflow import build_candidate_summary
from app.core.config import settings
from app.main import app
from app.services.rag import RAGService
from app.services.vector_db import VectorDBService
from tests.test_security import _register_and_login


def _make_pdf(text: str = "Alice Engineer - Python FastAPI Docker") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    pdf_bytes = doc.write()
    doc.close()
    return pdf_bytes


def _upload_sample(client: TestClient, headers: dict, filename: str = "sample.pdf") -> int:
    with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
         patch("app.api.endpoints.resumes.VectorDBService") as mock_vector_db_cls, \
         patch("app.api.endpoints.resumes.EmbeddingsService") as mock_embeddings_cls:
        mock_llm = AsyncMock()
        mock_llm.generate.return_value = json.dumps({
            "name": "Audit Candidate",
            "contact": {"email": "audit@example.com"},
            "education": [{"degree": "B.S.", "major": "Computer Science", "institution": "MIT"}],
            "experience": [{
                "job_title": "Engineer",
                "company": "Acme",
                "start_date": "2020-01",
                "end_date": "Present",
                "description": "Built APIs",
            }],
            "skills": {"hard_skills": ["Python"], "soft_skills": []},
        })
        mock_get_llm.return_value = mock_llm
        mock_embeddings = MagicMock()
        mock_embeddings.generate_embeddings_batch = AsyncMock(
            side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
        )
        mock_embeddings_cls.return_value = mock_embeddings
        mock_vector_db = MagicMock()
        mock_vector_db.upsert_chunks = AsyncMock()
        mock_vector_db_cls.return_value = mock_vector_db

        resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": (filename, _make_pdf(), "application/pdf")},
            headers=headers,
        )
        assert resp.status_code == 201
        return resp.json()["id"]


def test_login_lockout_blocks_even_valid_password():
    with TestClient(app) as client:
        email = f"lockout-{uuid.uuid4()}@example.com"
        client.post("/api/v1/auth/register", json={"email": email, "password": "correctpass123"})

        for _ in range(10):
            bad = client.post("/api/v1/auth/token", data={"username": email, "password": "wrong"})
            assert bad.status_code == 401

        blocked_right = client.post(
            "/api/v1/auth/token",
            data={"username": email, "password": "correctpass123"},
        )
        assert blocked_right.status_code == 429


def test_per_user_quota_rejection_does_not_drain_global_quota():
    with TestClient(app) as client, \
         patch.object(settings, "AI_DAILY_USER_LIMIT", 1), \
         patch.object(settings, "AI_DAILY_GLOBAL_LIMIT", 2):
        user_a = _register_and_login(client, f"qa-{uuid.uuid4()}@example.com", "pass12345")
        user_b = _register_and_login(client, f"qb-{uuid.uuid4()}@example.com", "pass12345")
        headers_a = {"Authorization": f"Bearer {user_a}"}
        headers_b = {"Authorization": f"Bearer {user_b}"}

        # User A consumes 1st global + 1st user call
        resume_a = _upload_sample(client, headers_a)

        # User A retries 5 times while over user limit -> must not burn User B's global slot
        for idx in range(5):
            with patch("app.api.endpoints.resumes.get_llm_provider"):
                throttled = client.post(
                    f"/api/v1/resumes/{resume_a}/optimize-bullet",
                    json={"bullet_point": f"Bullet {idx}"},
                    headers=headers_a,
                )
            assert throttled.status_code == 429

        # User B can still use the 2nd global slot
        resume_b = _upload_sample(client, headers_b)
        assert isinstance(resume_b, int)


def test_cached_rag_chat_does_not_burn_daily_quota():
    with TestClient(app) as client, \
         patch.object(settings, "AI_DAILY_USER_LIMIT", 1), \
         patch.object(settings, "AI_DAILY_GLOBAL_LIMIT", 5):
        token = _register_and_login(client, f"ragq-{uuid.uuid4()}@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}

        with patch.object(settings, "AI_DAILY_USER_LIMIT", 2):
            resume_id = _upload_sample(client, headers)

            with patch("app.services.rag.EmbeddingsService") as mock_emb_cls, \
                 patch("app.services.rag.VectorDBService") as mock_vdb_cls, \
                 patch("app.services.rag.get_llm_provider") as mock_llm_fn:
                mock_emb = MagicMock()
                mock_emb.generate_embedding = AsyncMock(return_value=[0.1] * 768)
                mock_emb_cls.return_value = mock_emb
                mock_vdb = MagicMock()
                mock_vdb.search_resumes = AsyncMock(return_value=[{
                    "id": 1,
                    "score": 0.9,
                    "payload": {"candidate_name": "Audit", "text": "Python and FastAPI"},
                }])
                mock_vdb_cls.return_value = mock_vdb
                mock_llm = AsyncMock()
                mock_llm.generate.return_value = "Strong Python skills."
                mock_llm_fn.return_value = mock_llm

                first = client.post(
                    f"/api/v1/resumes/{resume_id}/chat",
                    json={"query": "What are my skills?"},
                    headers=headers,
                )
                assert first.status_code == 200

                # Identical question hits _rag_cache and must not hit AI_DAILY_USER_LIMIT=2
                second = client.post(
                    f"/api/v1/resumes/{resume_id}/chat",
                    json={"query": "What are my skills?"},
                    headers=headers,
                )
                assert second.status_code == 200
                assert second.json()["answer"] == "Strong Python skills."


def test_chat_returns_503_when_vector_search_fails():
    with TestClient(app) as client:
        token = _register_and_login(client, f"rag503-{uuid.uuid4()}@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}
        resume_id = _upload_sample(client, headers)

        with patch("app.services.rag.EmbeddingsService") as mock_emb_cls, \
             patch("app.services.rag.VectorDBService") as mock_vdb_cls, \
             patch("app.services.rag.get_llm_provider"):
            mock_emb = MagicMock()
            mock_emb.generate_embedding = AsyncMock(return_value=[0.1] * 768)
            mock_emb_cls.return_value = mock_emb
            mock_vdb = MagicMock()
            mock_vdb.search_resumes = AsyncMock(side_effect=RuntimeError("Qdrant down"))
            mock_vdb_cls.return_value = mock_vdb

            resp = client.post(
                f"/api/v1/resumes/{resume_id}/chat",
                json={"query": "Python?"},
                headers=headers,
            )
            assert resp.status_code == 503


def test_batch_endpoints_handle_one_based_indices_nan_and_malformed_output():
    with TestClient(app) as client:
        token = _register_and_login(client, f"batchfix-{uuid.uuid4()}@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}
        resume_id = _upload_sample(client, headers)

        # 1-based indices in batch JD match must preserve both distinct results
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = json.dumps({
                "results": [
                    {"index": 1, "score": 88, "reasoning": "First JD fit"},
                    {"index": 2, "score": 42, "reasoning": "Second JD mismatch"},
                ]
            })
            mock_get_llm.return_value = mock_llm
            resp = client.post(
                f"/api/v1/resumes/{resume_id}/match-jds",
                json={"job_descriptions": ["Python Engineer", "Nurse"]},
                headers=headers,
            )
            assert resp.status_code == 200
            items = resp.json()["results"]
            assert [item["match_score"] for item in items] == [88.0, 42.0]
            assert [item["evaluation_reasoning"] for item in items] == ["First JD fit", "Second JD mismatch"]

        # NaN score must return 503 instead of clamping to 100.0
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = '{"results": [{"index": 0, "score": NaN, "reasoning": "Bad"}]}'
            mock_get_llm.return_value = mock_llm
            nan_resp = client.post(
                f"/api/v1/resumes/{resume_id}/match-jds",
                json={"job_descriptions": ["Go Engineer"]},
                headers=headers,
            )
            assert nan_resp.status_code == 503

        # Single bullet optimizer failure must return 503 (not 500)
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm:
            mock_llm = AsyncMock()
            mock_llm.generate.side_effect = RuntimeError("Provider down")
            mock_get_llm.return_value = mock_llm
            bullet_err = client.post(
                f"/api/v1/resumes/{resume_id}/optimize-bullet",
                json={"bullet_point": "Built services"},
                headers=headers,
            )
            assert bullet_err.status_code == 503

        # Batch item length limit enforced (422)
        too_long_batch = client.post(
            f"/api/v1/resumes/{resume_id}/match-jds",
            json={"job_descriptions": ["x" * 10001]},
            headers=headers,
        )
        assert too_long_batch.status_code == 422


def test_upload_non_json_falls_back_and_truncates_long_filename():
    with TestClient(app) as client:
        email = f"nonjson-{uuid.uuid4()}@example.com"
        token = _register_and_login(client, email, "pass12345")
        headers = {"Authorization": f"Bearer {token}"}
        long_name = ("a" * 520) + ".pdf"

        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
             patch("app.api.endpoints.resumes.VectorDBService") as mock_vector_db_cls, \
             patch("app.api.endpoints.resumes.EmbeddingsService") as mock_embeddings_cls:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = "Here is a summary without JSON."
            mock_get_llm.return_value = mock_llm
            mock_embeddings = MagicMock()
            mock_embeddings.generate_embeddings_batch = AsyncMock(
                side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
            )
            mock_embeddings_cls.return_value = mock_embeddings
            mock_vector_db = MagicMock()
            mock_vector_db.upsert_chunks = AsyncMock()
            mock_vector_db_cls.return_value = mock_vector_db

            resp = client.post(
                "/api/v1/resumes/upload",
                files={"file": (long_name, _make_pdf("Fallback Candidate"), "application/pdf")},
                headers=headers,
            )
            assert resp.status_code == 201
            assert len(resp.json()["filename"]) <= 500
            assert resp.json()["parsed_profile"]["skills"] == {"hard_skills": [], "soft_skills": []}


def test_upload_commit_failure_triggers_vector_cleanup_compensation():
    with TestClient(app) as client:
        token = _register_and_login(client, f"comp-{uuid.uuid4()}@example.com", "pass12345")
        headers = {"Authorization": f"Bearer {token}"}

        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
             patch("app.api.endpoints.resumes.VectorDBService") as mock_vector_db_cls, \
             patch("app.api.endpoints.resumes.EmbeddingsService") as mock_embeddings_cls:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = json.dumps({"name": "Comp User", "skills": {"hard_skills": [], "soft_skills": []}})
            mock_get_llm.return_value = mock_llm
            mock_embeddings = MagicMock()
            mock_embeddings.generate_embeddings_batch = AsyncMock(return_value=[[0.1] * 768])
            mock_embeddings_cls.return_value = mock_embeddings
            mock_vector_db = MagicMock()
            mock_vector_db.upsert_chunks = AsyncMock()
            mock_vector_db.delete_resume_points = AsyncMock()
            mock_vector_db_cls.return_value = mock_vector_db

            with patch("sqlalchemy.ext.asyncio.AsyncSession.commit", new=AsyncMock(side_effect=RuntimeError("DB commit failed"))):
                resp = client.post(
                    "/api/v1/resumes/upload",
                    files={"file": ("comp.pdf", _make_pdf(), "application/pdf")},
                    headers=headers,
                )
            assert resp.status_code == 500
            mock_vector_db.delete_resume_points.assert_awaited_once()


def test_candidate_summary_preserves_dates_and_major():
    summary = build_candidate_summary({
        "name": "Alice",
        "experience": [{
            "job_title": "Backend Dev",
            "company": "Acme",
            "start_date": "2020-01",
            "end_date": "2024-06",
            "description": "Scaled APIs",
        }],
        "education": [{
            "degree": "B.S.",
            "major": "Computer Science",
            "institution": "MIT",
            "graduation_year": 2020,
        }],
    })
    assert "2020-01 to 2024-06" in summary
    assert "B.S. in Computer Science from MIT (2020)" in summary


@pytest.mark.asyncio
async def test_qdrant_init_rejects_dimension_mismatch_and_delete_ignores_missing_collection():
    service = VectorDBService()
    service.client = AsyncMock()
    service.client.get_collections.return_value = SimpleNamespace(
        collections=[SimpleNamespace(name="resumes")]
    )
    service.client.get_collection.return_value = SimpleNamespace(
        config=SimpleNamespace(params=SimpleNamespace(vectors=SimpleNamespace(size=768))),
        payload_schema={"resume_id": {}},
    )

    with pytest.raises(ValueError, match="vector size 768, expected 384"):
        await service.init_collection("resumes", size=384)

    service.client.scroll.side_effect = ValueError("Collection resumes not found")
    await service.delete_resume_points(resume_id=1, collection_name="resumes")


@pytest.mark.asyncio
async def test_rag_short_resume_bypass_skips_embeddings():
    with patch.object(settings, "RAG_SKIP_EMBEDDINGS_BELOW_CHARS", 5000), \
         patch("app.services.rag.EmbeddingsService") as mock_emb_cls, \
         patch("app.services.rag.VectorDBService") as mock_vdb_cls, \
         patch("app.services.rag.get_llm_provider") as mock_llm_fn:
        mock_emb = MagicMock()
        mock_emb.generate_embedding = AsyncMock()
        mock_emb_cls.return_value = mock_emb
        mock_vdb = MagicMock()
        mock_vdb.search_resumes = AsyncMock()
        mock_vdb_cls.return_value = mock_vdb
        mock_llm = AsyncMock()
        mock_llm.generate.return_value = "Direct context answer."
        mock_llm_fn.return_value = mock_llm

        answer = await RAGService().answer_candidate_query(
            query="What is my experience?",
            resume_id=99,
            raw_text="Python FastAPI engineer for 5 years.",
        )
        assert answer == "Direct context answer."
        mock_emb.generate_embedding.assert_not_called()
        mock_vdb.search_resumes.assert_not_called()
