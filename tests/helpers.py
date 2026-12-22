"""Shared minimal helpers for the consolidated test suite."""

import io
import json
from unittest.mock import AsyncMock, MagicMock, patch

import docx
import pymupdf
from fastapi.testclient import TestClient


def register_and_login(client: TestClient, email: str, password: str = "pass12345") -> str:
    reg = client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert reg.status_code == 201
    login = client.post("/api/v1/auth/token", data={"username": email, "password": password})
    assert login.status_code == 200
    return login.json()["access_token"]


def make_pdf(text: str = "Alice Engineer - Python FastAPI PostgreSQL") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def make_docx(text: str = "Alice Engineer - Python FastAPI PostgreSQL") -> bytes:
    doc = docx.Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def upload_sample_resume(
    client: TestClient,
    headers: dict,
    *,
    filename: str = "sample.pdf",
    pdf_bytes: bytes | None = None,
    llm_payload: str | None = None,
) -> int:
    payload = llm_payload or json.dumps({
        "name": "Alice Engineer",
        "contact": {"email": "alice@example.com"},
        "education": [{"degree": "B.S.", "major": "Computer Science", "institution": "MIT"}],
        "experience": [{
            "job_title": "Engineer",
            "company": "Acme",
            "start_date": "2020-01",
            "end_date": "Present",
            "description": "Built backend APIs",
        }],
        "skills": {"hard_skills": ["Python", "FastAPI"], "soft_skills": []},
    })
    with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
         patch("app.api.endpoints.resumes.VectorDBService") as mock_vdb_cls, \
         patch("app.api.endpoints.resumes.EmbeddingsService") as mock_emb_cls:
        mock_llm = AsyncMock()
        mock_llm.generate.return_value = payload
        mock_get_llm.return_value = mock_llm
        mock_emb = MagicMock()
        mock_emb.generate_embeddings_batch = AsyncMock(
            side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
        )
        mock_emb_cls.return_value = mock_emb
        mock_vdb = MagicMock()
        mock_vdb.upsert_chunks = AsyncMock(return_value=["p1"])
        mock_vdb_cls.return_value = mock_vdb

        resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": (filename, pdf_bytes or make_pdf(), "application/pdf")},
            headers=headers,
        )
        assert resp.status_code == 201
        return resp.json()["id"]
