import uuid

import fitz
import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch

from app.main import app

client = TestClient(app)


def _get_auth_token(test_client):
    """Register a temporary candidate and return their JWT token."""
    email = f"api-test-{uuid.uuid4()}@example.com"
    test_client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "testpass123"}
    )
    resp = test_client.post(
        "/api/v1/auth/token",
        data={"username": email, "password": "testpass123"}
    )
    return resp.json()["access_token"]


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "online"


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@patch("app.main._check_qdrant", new_callable=AsyncMock)
@patch("app.main._check_database", new_callable=AsyncMock)
def test_dependency_health_endpoint(mock_database, mock_qdrant):
    response = client.get("/health/dependencies")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "dependencies": {"postgres": "ok", "qdrant": "ok"},
    }
    mock_database.assert_awaited_once()
    mock_qdrant.assert_awaited_once()


@patch("app.main._check_qdrant", new_callable=AsyncMock)
@patch("app.main._check_database", new_callable=AsyncMock)
def test_dependency_health_endpoint_reports_failure(mock_database, mock_qdrant):
    mock_qdrant.side_effect = RuntimeError("connection failed")

    response = client.get("/health/dependencies")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "dependencies": {"postgres": "ok", "qdrant": "error"},
    }
    assert "connection failed" not in response.text


@patch("app.services.vector_db.VectorDBService.init_collection")
@patch("app.services.vector_db.VectorDBService.upsert_chunks")
@patch("app.services.embeddings.EmbeddingsService.generate_embedding")
@patch("app.api.endpoints.resumes.get_llm_provider")
def test_upload_resume_endpoint(mock_get_llm, mock_embed, mock_upsert, mock_init):
    """
    Test resume uploading endpoint with mock LLM, mock vector DB, and real DB transaction.
    """
    # Configure mock embeddings output
    mock_embed.return_value = [0.1] * 768

    # Configure mock LLM provider
    mock_provider = AsyncMock()
    mock_provider.generate.return_value = """{
        "name": "Johnathan Developer",
        "contact": {
            "email": "johnathan.dev@example.com",
            "phone": "555-019-2834",
            "location": "Austin, Texas",
            "linkedin": "linkedin.com/in/johndev"
        },
        "education": [],
        "experience": [],
        "skills": {
            "hard_skills": ["Python", "SQL"],
            "soft_skills": ["Communication"]
        }
    }"""
    mock_get_llm.return_value = mock_provider

    # Dynamically generate a simple PDF byte stream
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), "Johnathan Developer")
    pdf_bytes = doc.write()
    doc.close()

    # Send mock multipart POST request with auth token
    with TestClient(app) as test_client:
        token = _get_auth_token(test_client)
        response = test_client.post(
            "/api/v1/resumes/upload",
            files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
            headers={"Authorization": f"Bearer {token}"}
        )

    # Assert correct status code and response payload structure
    assert response.status_code == 201
    data = response.json()
    assert data["filename"] == "resume.pdf"
    assert data["parsed_profile"]["name"] == "Johnathan Developer"
    assert data["parsed_profile"]["contact"]["email"] == "johnathan.dev@example.com"

    # Assert database persistence (checks if DB generated primary key ID)
    assert "id" in data
    assert isinstance(data["id"], int)

    # Assert mocks were called
    mock_embed.assert_called_once()
    mock_upsert.assert_called_once()
