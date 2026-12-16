import uuid

import fitz
import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch, MagicMock

from app.main import app


@pytest.fixture
def unique_email():
    return f"user-{uuid.uuid4()}@example.com"


def _register_and_login(client, email, password, role="candidate"):
    """Helper: register a user and return their JWT token."""
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "role": role}
    )
    resp = client.post(
        "/api/v1/auth/token",
        data={"username": email, "password": password}
    )
    return resp.json()["access_token"]


def test_user_registration_and_login(unique_email):
    with TestClient(app) as client:
        # 1. Register candidate
        reg_response = client.post(
            "/api/v1/auth/register",
            json={"email": unique_email, "password": "securepassword123", "role": "candidate"}
        )
        assert reg_response.status_code == 201
        data = reg_response.json()
        assert data["email"] == unique_email
        assert data["role"] == "candidate"

        # 2. Try duplicate email registration
        dup_response = client.post(
            "/api/v1/auth/register",
            json={"email": unique_email, "password": "securepassword123", "role": "candidate"}
        )
        assert dup_response.status_code == 400

        # 3. Log in
        login_response = client.post(
            "/api/v1/auth/token",
            data={"username": unique_email, "password": "securepassword123"}
        )
        assert login_response.status_code == 200
        token_data = login_response.json()
        assert "access_token" in token_data
        assert token_data["token_type"] == "bearer"


def test_resume_upload_requires_auth():
    """Uploading a resume without authentication should return 401."""
    with TestClient(app) as client:
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 50), "Test Resume")
        pdf_bytes = doc.write()
        doc.close()

        resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("test.pdf", pdf_bytes, "application/pdf")}
        )
        assert resp.status_code == 401





@patch("app.api.endpoints.resumes.RAGService")
def test_interactive_resume_chat(mock_rag_cls, unique_email):
    mock_rag = MagicMock()
    mock_rag.answer_candidate_query = AsyncMock(return_value="Alice is proficient in Python.")
    mock_rag_cls.return_value = mock_rag

    with TestClient(app) as client:
        cand_email = f"chat-{unique_email}"
        cand_token = _register_and_login(client, cand_email, "chatpass", "candidate")

        # Chat with a non-existent resume should return 404
        chat_err = client.post(
            "/api/v1/resumes/99999/chat",
            json={"query": "What are Alice's skills?"},
            headers={"Authorization": f"Bearer {cand_token}"}
        )
        assert chat_err.status_code == 404


@patch("app.api.endpoints.resumes.ATSService")
@patch("app.api.endpoints.resumes.app_graph")
@patch("app.api.endpoints.resumes.EmbeddingsService")
@patch("app.api.endpoints.resumes.VectorDBService")
@patch("app.api.endpoints.resumes.get_llm_provider")
def test_candidate_match_and_ats_feedback(
    mock_get_llm, mock_vector_db_cls, mock_embeddings_cls, mock_graph, mock_ats_cls, unique_email
):
    # Mock LLM, Embeddings and Graph
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embedding = AsyncMock(return_value=[0.1] * 768)
    mock_embeddings.generate_embeddings_batch = AsyncMock(side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts])
    mock_embeddings_cls.return_value = mock_embeddings

    mock_provider = AsyncMock()
    mock_provider.generate.return_value = '{"name": "Bob Dev", "skills": {"hard_skills": ["Python"]}}'
    mock_get_llm.return_value = mock_provider

    mock_vector_db = MagicMock()
    mock_vector_db.upsert_chunks = AsyncMock()
    mock_vector_db.upsert_resume = AsyncMock()
    mock_vector_db_cls.return_value = mock_vector_db

    mock_graph.ainvoke = AsyncMock(return_value={"match_score": 75.0, "evaluation_reasoning": "Good candidate"})

    # Mock ATS Service
    mock_ats = MagicMock()
    mock_ats.generate_ats_feedback = AsyncMock(return_value={
        "score": 90.0,
        "formatting_feedback": "Perfect layout",
        "skills_feedback": "Strong skill set",
        "completeness_feedback": "Complete profile",
        "suggestions": ["Add links to portfolio"]
    })
    mock_ats_cls.return_value = mock_ats

    with TestClient(app) as client:
        # Register candidate A, candidate B
        cand_a_token = _register_and_login(client, f"cand-a-{unique_email}", "candapass", "candidate")
        cand_b_token = _register_and_login(client, f"cand-b-{unique_email}", "candbpass", "candidate")

        # Candidate A uploads their resume
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 50), "Bob Dev")
        pdf_bytes = doc.write()
        doc.close()

        upload_resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("bob_resume.pdf", pdf_bytes, "application/pdf")},
            headers={"Authorization": f"Bearer {cand_a_token}"}
        )
        assert upload_resp.status_code == 201
        resume_id = upload_resp.json()["id"]

        # 1. Candidate A matches their own resume dynamically (Should succeed)
        match_resp = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "Looking for a Python Developer."},
            headers={"Authorization": f"Bearer {cand_a_token}"}
        )
        assert match_resp.status_code == 200
        assert match_resp.json()["match_score"] == 75.0
        assert match_resp.json()["evaluation_reasoning"] == "Good candidate"

        # 2. Unauthenticated dynamic match (Should return 401)
        match_unauth = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "Looking for a Python Developer."}
        )
        assert match_unauth.status_code == 401

        # 3. Candidate B matches Candidate A's resume (Should fail with 403)
        match_err = client.post(
            f"/api/v1/resumes/{resume_id}/match-jd",
            json={"job_description": "Looking for a Python Developer."},
            headers={"Authorization": f"Bearer {cand_b_token}"}
        )
        assert match_err.status_code == 403

        # 4. Candidate A checks general ATS feedback for their own resume (Should succeed)
        feedback_resp = client.post(
            f"/api/v1/resumes/{resume_id}/ats-feedback",
            headers={"Authorization": f"Bearer {cand_a_token}"}
        )
        assert feedback_resp.status_code == 200
        assert feedback_resp.json()["score"] == 90.0
        assert feedback_resp.json()["formatting_feedback"] == "Perfect layout"

        # 5. Candidate B checks ATS feedback for Candidate A's resume (Should fail with 403)
        feedback_err = client.post(
            f"/api/v1/resumes/{resume_id}/ats-feedback",
            headers={"Authorization": f"Bearer {cand_b_token}"}
        )
        assert feedback_err.status_code == 403

        # 6. Candidate B chats with Candidate A's resume (Should fail with 403)
        with patch("app.api.endpoints.resumes.RAGService") as mock_rag_cls:
            mock_rag = MagicMock()
            mock_rag.answer_candidate_query = AsyncMock(return_value="Your resume has strong skills.")
            mock_rag_cls.return_value = mock_rag

            chat_err = client.post(
                f"/api/v1/resumes/{resume_id}/chat",
                json={"query": "What can I improve?"},
                headers={"Authorization": f"Bearer {cand_b_token}"}
            )
            assert chat_err.status_code == 403

            # 7. Candidate A chats with Candidate A's resume (Should succeed with 200)
            chat_ok = client.post(
                f"/api/v1/resumes/{resume_id}/chat",
                json={"query": "What can I improve in my resume?"},
                headers={"Authorization": f"Bearer {cand_a_token}"}
            )
            assert chat_ok.status_code == 200
            assert chat_ok.json()["answer"] == "Your resume has strong skills."



