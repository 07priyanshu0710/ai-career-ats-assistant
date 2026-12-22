"""Security controls: auth rate-limiting, email/password bounds, upload caps, and daily AI quotas."""

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from app.core.config import settings
from app.core.rate_limit import clear_all_rate_limiters
from app.core.upload_limit import UploadBodyLimitMiddleware
from app.main import app
from tests.helpers import make_pdf, register_and_login, upload_sample_resume


def test_auth_email_normalization_and_password_bounds():
    with TestClient(app) as client:
        mixed = f"MixedCase-{uuid.uuid4()}@Example.com"
        lower = mixed.lower()

        assert client.post("/api/v1/auth/register", json={"email": mixed, "password": "normpass123"}).status_code == 201
        assert client.post("/api/v1/auth/register", json={"email": lower, "password": "normpass123"}).status_code == 400
        assert client.post("/api/v1/auth/token", data={"username": lower, "password": "normpass123"}).status_code == 200
        # bcrypt silently truncates >72 bytes
        assert client.post("/api/v1/auth/register", json={"email": f"b-{uuid.uuid4()}@example.com", "password": "x" * 73}).status_code == 422


def test_login_lockout_and_rate_limit_bucket_isolation():
    with TestClient(app) as client:
        victim = f"victim-{uuid.uuid4()}@example.com"
        attacker = f"attacker-{uuid.uuid4()}@example.com"
        client.post("/api/v1/auth/register", json={"email": victim, "password": "victimpass123"})
        client.post("/api/v1/auth/register", json={"email": attacker, "password": "attackerpass123"})

        # 10 wrong attempts lock out victim even with the valid password
        for _ in range(10):
            assert client.post("/api/v1/auth/token", data={"username": victim, "password": "wrong"}).status_code == 401
        blocked = client.post("/api/v1/auth/token", data={"username": victim, "password": "victimpass123"})
        assert blocked.status_code == 429 and blocked.headers.get("Retry-After") == "60"

        # Attacker logging into their own account must NOT clear victim's lockout
        assert client.post("/api/v1/auth/token", data={"username": attacker, "password": "attackerpass123"}).status_code == 200
        assert client.post("/api/v1/auth/token", data={"username": victim, "password": "wrong"}).status_code == 429

        # Successful login on a non-locked account resets its own failure counter
        clear_all_rate_limiters()
        for _ in range(5):
            assert client.post("/api/v1/auth/token", data={"username": victim, "password": "wrong"}).status_code == 401
        assert client.post("/api/v1/auth/token", data={"username": victim, "password": "victimpass123"}).status_code == 200
        for _ in range(10):
            assert client.post("/api/v1/auth/token", data={"username": victim, "password": "wrong"}).status_code == 401
        assert client.post("/api/v1/auth/token", data={"username": victim, "password": "wrong"}).status_code == 429

        # Exhausting register bucket (fresh or duplicate attempts) must not lock login
        clear_all_rate_limiters()
        for i in range(10):
            client.post("/api/v1/auth/register", json={"email": f"spam-{i}-{uuid.uuid4()}@example.com", "password": "spampass123"})
        reg_throttled = client.post("/api/v1/auth/register", json={"email": f"spam-{uuid.uuid4()}@example.com", "password": "spampass123"})
        assert reg_throttled.status_code == 429
        assert client.post("/api/v1/auth/token", data={"username": victim, "password": "victimpass123"}).status_code == 200


def test_upload_and_expanded_text_limits_enforced_before_ai():
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {register_and_login(client, f'lim-{uuid.uuid4()}@example.com')}"}
        assert client.post(
            "/api/v1/resumes/upload",
            files={"file": ("huge.pdf", b"x" * (11 * 1024 * 1024), "application/pdf")},
            headers=headers,
        ).status_code == 413

        parser = MagicMock()
        parser.parse.return_value = ("x" * 101, {})
        with patch("app.api.endpoints.resumes.ParserFactory.get_parser", return_value=parser), \
             patch("app.api.endpoints.resumes.get_llm_provider") as mock_llm, \
             patch.object(settings, "MAX_EXTRACTED_TEXT_CHARS", 100):
            resp = client.post(
                "/api/v1/resumes/upload",
                files={"file": ("expanded.docx", b"small archive", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                headers=headers,
            )
        assert resp.status_code == 413
        mock_llm.assert_not_called()

    # ASGI body limit middleware stops oversized bodies before endpoint parsing
    called = False

    async def endpoint(request):
        nonlocal called
        called = True
        await request.form()
        return PlainTextResponse("ok")

    mini_app = Starlette(routes=[Route("/api/v1/resumes/upload", endpoint, methods=["POST"])])
    mini_app.add_middleware(UploadBodyLimitMiddleware, max_file_bytes=16)
    with TestClient(mini_app) as client:
        res = client.post("/api/v1/resumes/upload", files={"file": ("big.pdf", b"x" * 70_000, "application/pdf")})
    assert res.status_code == 413 and called is False


def test_daily_quota_isolation_failure_and_cache_exemptions():
    with TestClient(app) as client, \
         patch.object(settings, "AI_DAILY_USER_LIMIT", 1), \
         patch.object(settings, "AI_DAILY_GLOBAL_LIMIT", 2):
        headers_a = {"Authorization": f"Bearer {register_and_login(client, f'qa-{uuid.uuid4()}@example.com')}"}
        headers_b = {"Authorization": f"Bearer {register_and_login(client, f'qb-{uuid.uuid4()}@example.com')}"}

        # Failed AI upload (503) must NOT burn User A's 1/day budget
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm:
            mock_llm = AsyncMock()
            mock_llm.generate.side_effect = RuntimeError("Upstream 503")
            mock_get_llm.return_value = mock_llm
            assert client.post(
                "/api/v1/resumes/upload",
                files={"file": ("fail.pdf", make_pdf(), "application/pdf")},
                headers=headers_a,
            ).status_code == 503

        # User A consumes 1st global + 1st user slot; repeated 429s must not drain User B's global slot
        resume_a = upload_sample_resume(client, headers_a)
        for idx in range(5):
            with patch("app.api.endpoints.resumes.get_llm_provider"):
                assert client.post(
                    f"/api/v1/resumes/{resume_a}/optimize-bullet",
                    json={"bullet_point": f"Bullet {idx}"},
                    headers=headers_a,
                ).status_code == 429
        assert isinstance(upload_sample_resume(client, headers_b), int)

    # Cached JD match and cached RAG chat must not burn daily quota
    with TestClient(app) as client, \
         patch.object(settings, "AI_DAILY_USER_LIMIT", 2), \
         patch.object(settings, "AI_DAILY_GLOBAL_LIMIT", 10):
        headers = {"Authorization": f"Bearer {register_and_login(client, f'qc-{uuid.uuid4()}@example.com')}"}
        resume_id = upload_sample_resume(client, headers)

        with patch("app.api.endpoints.resumes.app_graph") as mock_graph:
            mock_graph.ainvoke = AsyncMock(return_value={"match_score": 81.0, "evaluation_reasoning": "Good fit."})
            assert client.post(f"/api/v1/resumes/{resume_id}/match-jd", json={"job_description": "Python FastAPI"}, headers=headers).status_code == 200
            assert client.post(f"/api/v1/resumes/{resume_id}/match-jd", json={"job_description": "Python FastAPI"}, headers=headers).status_code == 200
            mock_graph.ainvoke.assert_awaited_once()
            # Uncached JD hits user limit=2
            assert client.post(f"/api/v1/resumes/{resume_id}/match-jd", json={"job_description": "Kubernetes SRE"}, headers=headers).status_code == 429

    with TestClient(app) as client, \
         patch.object(settings, "AI_DAILY_USER_LIMIT", 2), \
         patch.object(settings, "AI_DAILY_GLOBAL_LIMIT", 10):
        headers = {"Authorization": f"Bearer {register_and_login(client, f'qr-{uuid.uuid4()}@example.com')}"}
        resume_id = upload_sample_resume(client, headers)
        with patch("app.services.rag.get_llm_provider") as mock_llm_fn:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = "Strong Python skills."
            mock_llm_fn.return_value = mock_llm
            assert client.post(f"/api/v1/resumes/{resume_id}/chat", json={"query": "Skills?"}, headers=headers).status_code == 200
            assert client.post(f"/api/v1/resumes/{resume_id}/chat", json={"query": "Skills?"}, headers=headers).status_code == 200
            mock_llm.generate.assert_awaited_once()
