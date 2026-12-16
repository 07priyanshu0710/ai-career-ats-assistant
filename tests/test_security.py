import uuid

import fitz
import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch, MagicMock

from app.main import app
from app.core.config import settings
from app.core.rate_limit import clear_all_rate_limiters


def _reset_rate_limit_state():
    clear_all_rate_limiters()


def test_upload_size_limit_enforced():
    """Oversized uploads must be rejected with 413 before any parsing happens."""
    with TestClient(app) as client:
        _reset_rate_limit_state()
        token = _register_and_login(client, f"big-{uuid.uuid4()}@example.com", "bigpass123")

        oversized = b"x" * (11 * 1024 * 1024)  # 11 MB > 10 MB limit
        resp = client.post(
            "/api/v1/resumes/upload",
            files={"file": ("huge.pdf", oversized, "application/pdf")},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 413


def test_extracted_text_limit_enforced_before_ai_work():
    """A compact archive cannot expand into unbounded embedding work."""
    with TestClient(app) as client:
        token = _register_and_login(client, f"expanded-{uuid.uuid4()}@example.com", "expandedpass123")
        parser = MagicMock()
        parser.extract_text.return_value = "x" * 101

        with patch("app.api.endpoints.resumes.ParserFactory.get_parser", return_value=parser), \
             patch("app.api.endpoints.resumes.get_llm_provider") as mock_llm, \
             patch.object(settings, "MAX_EXTRACTED_TEXT_CHARS", 100):
            response = client.post(
                "/api/v1/resumes/upload",
                files={"file": ("expanded.docx", b"small archive", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                headers={"Authorization": f"Bearer {token}"},
            )

        assert response.status_code == 413
        mock_llm.assert_not_called()


def test_match_jd_surfaces_evaluation_failure():
    """A failed structured evaluation must become HTTP 503."""
    with TestClient(app) as client:
        _reset_rate_limit_state()
        token = _register_and_login(client, f"exh-{uuid.uuid4()}@example.com", "exhpass123")

        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
             patch("app.api.endpoints.resumes.VectorDBService") as mock_vector_db_cls, \
             patch("app.api.endpoints.resumes.EmbeddingsService") as mock_embeddings_cls:
            mock_provider = AsyncMock()
            mock_provider.generate.return_value = '{"name": "Exh User", "contact": {"email": "e@e.com", "phone": null, "location": null, "linkedin": null}, "education": [], "experience": [], "skills": {"hard_skills": ["Python"], "soft_skills": []}}'
            mock_get_llm.return_value = mock_provider
            mock_embeddings = MagicMock()
            mock_embeddings.generate_embeddings_batch = AsyncMock(
                side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
            )
            mock_embeddings_cls.return_value = mock_embeddings
            mock_vector_db = MagicMock()
            mock_vector_db.upsert_chunks = AsyncMock()
            mock_vector_db_cls.return_value = mock_vector_db

            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((50, 50), "Exh User")
            pdf_bytes = doc.write()
            doc.close()

            upload_resp = client.post(
                "/api/v1/resumes/upload",
                files={"file": ("exh.pdf", pdf_bytes, "application/pdf")},
                headers={"Authorization": f"Bearer {token}"}
            )
            assert upload_resp.status_code == 201
            resume_id = upload_resp.json()["id"]

        with patch("app.api.endpoints.resumes.app_graph") as mock_graph:
            mock_graph.ainvoke = AsyncMock(return_value={
                "match_score": 0.0,
                "evaluation_reasoning": "Job compatibility evaluation is temporarily unavailable.",
                "validation_errors": [],
                "evaluation_failed": True,
            })
            unavailable = client.post(
                f"/api/v1/resumes/{resume_id}/match-jd",
                json={"job_description": "Python developer"},
                headers={"Authorization": f"Bearer {token}"},
            )
        assert unavailable.status_code == 503


def test_login_rate_limiting():
    """Repeated failed logins from the same client must eventually return 429."""
    with TestClient(app) as client:
        _reset_rate_limit_state()
        try:
            for _ in range(10):
                resp = client.post(
                    "/api/v1/auth/token",
                    data={"username": "nobody@example.com", "password": "wrong"}
                )
                assert resp.status_code == 401

            # 11th consecutive failure is throttled
            resp = client.post(
                "/api/v1/auth/token",
                data={"username": "nobody@example.com", "password": "wrong"}
            )
            assert resp.status_code == 429
            assert resp.headers.get("Retry-After") == "60"
        finally:
            _reset_rate_limit_state()


def test_successful_login_resets_failure_counter():
    """A successful login clears the failure counter for that client."""
    with TestClient(app) as client:
        _reset_rate_limit_state()
        try:
            email = f"reset-{uuid.uuid4()}@example.com"
            client.post("/api/v1/auth/register", json={"email": email, "password": "resetpass123"})

            for _ in range(5):
                client.post(
                    "/api/v1/auth/token",
                    data={"username": email, "password": "wrong"}
                )
            ok = client.post(
                "/api/v1/auth/token",
                data={"username": email, "password": "resetpass123"}
            )
            assert ok.status_code == 200

            # Counter was reset: more failed attempts are allowed again
            for _ in range(10):
                failed = client.post(
                    "/api/v1/auth/token",
                    data={"username": email, "password": "wrong"}
                )
                assert failed.status_code == 401
            eleventh = client.post(
                "/api/v1/auth/token",
                data={"username": email, "password": "wrong"}
            )
            assert eleventh.status_code == 429
        finally:
            _reset_rate_limit_state()


def test_login_to_other_account_does_not_reset_failure_counter():
    """A valid attacker account cannot reset attempts against a victim account."""
    with TestClient(app) as client:
        _reset_rate_limit_state()
        try:
            victim = f"victim-{uuid.uuid4()}@example.com"
            attacker = f"attacker-{uuid.uuid4()}@example.com"
            client.post("/api/v1/auth/register", json={"email": victim, "password": "victimpass123"})
            client.post("/api/v1/auth/register", json={"email": attacker, "password": "attackerpass123"})

            for _ in range(10):
                failed = client.post(
                    "/api/v1/auth/token",
                    data={"username": victim, "password": "wrong"},
                )
                assert failed.status_code == 401

            attacker_login = client.post(
                "/api/v1/auth/token",
                data={"username": attacker, "password": "attackerpass123"},
            )
            assert attacker_login.status_code == 200

            victim_attempt = client.post(
                "/api/v1/auth/token",
                data={"username": victim, "password": "wrong"},
            )
            assert victim_attempt.status_code == 429
        finally:
            _reset_rate_limit_state()


def test_register_failures_do_not_lock_login():
    """
    Register and login use separate rate-limit buckets: exhausting the register
    bucket must not throttle a legitimate user's login (and vice versa).
    """
    with TestClient(app) as client:
        _reset_rate_limit_state()
        try:
            email = f"buckets-{uuid.uuid4()}@example.com"
            client.post("/api/v1/auth/register", json={"email": email, "password": "bucketpass123"})

            # Exhaust the register bucket with duplicate-registration attempts
            for _ in range(9):
                resp = client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "otherpass123"}
                )
                assert resp.status_code == 400
            throttled = client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": "otherpass123"}
            )
            assert throttled.status_code == 429

            # Login is unaffected by register failures
            ok = client.post(
                "/api/v1/auth/token",
                data={"username": email, "password": "bucketpass123"}
            )
            assert ok.status_code == 200
        finally:
            _reset_rate_limit_state()


def test_register_attempts_are_rate_limited():
    """
    Every registration attempt counts toward the register limit (not just
    failures), so fresh-account spam is bounded even with unique emails.
    """
    with TestClient(app) as client:
        _reset_rate_limit_state()
        try:
            for i in range(10):
                resp = client.post(
                    "/api/v1/auth/register",
                    json={"email": f"spam-{i}-{uuid.uuid4()}@example.com", "password": "spampass123"}
                )
                assert resp.status_code == 201

            throttled = client.post(
                "/api/v1/auth/register",
                json={"email": f"spam-{uuid.uuid4()}@example.com", "password": "spampass123"}
            )
            assert throttled.status_code == 429
            assert throttled.headers.get("Retry-After") == "60"
        finally:
            _reset_rate_limit_state()


def test_email_normalization_prevents_duplicates():
    """Mixed-case variants of the same email must map to one account."""
    with TestClient(app) as client:
        _reset_rate_limit_state()
        try:
            mixed = f"MixedCase-{uuid.uuid4()}@Example.com"
            lower = mixed.lower()

            first = client.post(
                "/api/v1/auth/register",
                json={"email": mixed, "password": "normpass123"}
            )
            assert first.status_code == 201

            # Duplicate in a different case is rejected
            dup = client.post(
                "/api/v1/auth/register",
                json={"email": lower, "password": "normpass123"}
            )
            assert dup.status_code == 400

            # Login with the lowercase variant works
            login = client.post(
                "/api/v1/auth/token",
                data={"username": lower, "password": "normpass123"}
            )
            assert login.status_code == 200
        finally:
            _reset_rate_limit_state()


def test_password_over_72_bytes_rejected():
    """bcrypt silently truncates beyond 72 bytes; longer passwords must be rejected."""
    with TestClient(app) as client:
        _reset_rate_limit_state()
        too_long = "x" * 73
        resp = client.post(
            "/api/v1/auth/register",
            json={"email": f"bytes-{uuid.uuid4()}@example.com", "password": too_long}
        )
        assert resp.status_code == 422


def _register_and_login(client, email, password):
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password}
    )
    resp = client.post(
        "/api/v1/auth/token",
        data={"username": email, "password": password}
    )
    return resp.json()["access_token"]
