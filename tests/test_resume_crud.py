import uuid

import fitz
import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch, MagicMock

from app.main import app


def _register_and_login(client, email, password):
    """Register a user and return their JWT token."""
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password}
    )
    resp = client.post(
        "/api/v1/auth/token",
        data={"username": email, "password": password}
    )
    return resp.json()["access_token"]


def _upload_resume(client, token, name="CRUD Candidate"):
    """Uploads a minimal PDF resume and returns the parsed resume id."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), name)
    pdf_bytes = doc.write()
    doc.close()

    resp = client.post(
        "/api/v1/resumes/upload",
        files={"file": ("crud_resume.pdf", pdf_bytes, "application/pdf")},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


@patch("app.api.endpoints.resumes.get_llm_provider")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
def test_resume_list_get_delete_lifecycle(mock_embeddings_cls, mock_vector_db_cls, mock_get_llm):
    mock_provider = AsyncMock()
    mock_provider.generate.return_value = """{
        "name": "CRUD Candidate",
        "contact": {"email": "crud@example.com", "phone": null, "location": null, "linkedin": null},
        "education": [],
        "experience": [],
        "skills": {"hard_skills": ["Python"], "soft_skills": []}
    }"""
    mock_get_llm.return_value = mock_provider

    mock_embeddings = MagicMock()
    mock_embeddings.generate_embeddings_batch = AsyncMock(
        side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
    )
    mock_embeddings_cls.return_value = mock_embeddings

    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db.delete_resume_points = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    with TestClient(app) as client:
        email = f"crud-{uuid.uuid4()}@example.com"
        token = _register_and_login(client, email, "crudpass123")
        resume_id = _upload_resume(client, token)

        # Unauthenticated access is rejected
        assert client.get("/api/v1/resumes").status_code == 401
        assert client.delete(f"/api/v1/resumes/{resume_id}").status_code == 401

        # List includes the uploaded resume
        list_resp = client.get("/api/v1/resumes", headers={"Authorization": f"Bearer {token}"})
        assert list_resp.status_code == 200
        items = list_resp.json()
        assert any(item["id"] == resume_id and item["filename"] == "crud_resume.pdf" for item in items)

        # Detail returns the parsed profile
        detail_resp = client.get(f"/api/v1/resumes/{resume_id}", headers={"Authorization": f"Bearer {token}"})
        assert detail_resp.status_code == 200
        assert detail_resp.json()["parsed_profile"]["name"] == "CRUD Candidate"

        # Other users cannot see or delete this resume
        other_token = _register_and_login(client, f"other-{uuid.uuid4()}@example.com", "crudpass123")
        assert client.get(f"/api/v1/resumes/{resume_id}", headers={"Authorization": f"Bearer {other_token}"}).status_code == 403
        assert client.delete(f"/api/v1/resumes/{resume_id}", headers={"Authorization": f"Bearer {other_token}"}).status_code == 403

        # Delete removes the row and triggers vector point cleanup
        del_resp = client.delete(f"/api/v1/resumes/{resume_id}", headers={"Authorization": f"Bearer {token}"})
        assert del_resp.status_code == 204
        assert client.get(f"/api/v1/resumes/{resume_id}", headers={"Authorization": f"Bearer {token}"}).status_code == 404
        mock_vector_db.delete_resume_points.assert_called_once_with(resume_id=resume_id)

        # A Qdrant outage must not acknowledge deletion or remove the SQL row.
        retained_resume_id = _upload_resume(client, token)
        mock_vector_db.delete_resume_points.side_effect = RuntimeError("Qdrant unavailable")
        failed_delete = client.delete(
            f"/api/v1/resumes/{retained_resume_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert failed_delete.status_code == 503
        retained = client.get(
            f"/api/v1/resumes/{retained_resume_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert retained.status_code == 200

        # Unknown ids 404
        assert client.delete("/api/v1/resumes/99999", headers={"Authorization": f"Bearer {token}"}).status_code == 404


@patch("app.api.endpoints.resumes.get_llm_provider")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.EmbeddingsService")
def test_chat_and_match_input_validation(mock_embeddings_cls, mock_vector_db_cls, mock_get_llm):
    """Empty/oversized chat queries and job descriptions must be rejected early."""
    mock_provider = AsyncMock()
    mock_provider.generate.return_value = """{
        "name": "Validation Candidate",
        "contact": {"email": "val@example.com", "phone": null, "location": null, "linkedin": null},
        "education": [],
        "experience": [],
        "skills": {"hard_skills": ["Python"], "soft_skills": []}
    }"""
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
        token = _register_and_login(client, f"val-{uuid.uuid4()}@example.com", "valpass123")
        resume_id = _upload_resume(client, token)
        headers = {"Authorization": f"Bearer {token}"}

        # Whitespace-only chat query -> 400 (guards the empty-embedding 500)
        empty_chat = client.post(
            f"/api/v1/resumes/{resume_id}/chat",
            json={"query": "   "},
            headers=headers
        )
        assert empty_chat.status_code == 400

        # Oversized chat query -> 422
        big_chat = client.post(
            f"/api/v1/resumes/{resume_id}/chat",
            json={"query": "q" * 2001},
            headers=headers
        )
        assert big_chat.status_code == 422

        # Whitespace-only job description -> 400
        empty_match = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "\n\t "},
            headers=headers
        )
        assert empty_match.status_code == 400

        # Oversized job description -> 422
        big_match = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "j" * 10001},
            headers=headers
        )
        assert big_match.status_code == 422
