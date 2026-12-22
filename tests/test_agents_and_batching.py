"""LangGraph evaluator workflow, ATS caching/force-refresh, and batch endpoint edge cases."""

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.agents.workflow import app_graph, build_candidate_summary
from app.core.config import settings
from app.main import app
from app.services.ats import ATSGenerationError, ATSService, _ats_cache
from tests.helpers import make_pdf, register_and_login, upload_sample_resume

PROFILE = {
    "name": "Alice Vance",
    "contact": {"email": "alice@example.com"},
    "skills": {"hard_skills": ["Python", "FastAPI", "SQL"], "soft_skills": ["Communication"]},
    "experience": [{"job_title": "Backend Engineer", "company": "TechCorp", "start_date": "2020-01", "end_date": "2024-06", "description": "Built APIs"}],
    "education": [{"degree": "B.S.", "major": "Computer Science", "institution": "MIT", "graduation_year": 2020}],
}


@pytest.mark.asyncio
async def test_agent_workflow_success_clamping_mock_and_summary():
    provider = AsyncMock()
    provider.generate.return_value = '{"score": 140, "reasoning": "Strong Python fit."}'
    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        result = await app_graph.ainvoke({"parsed_json": PROFILE, "job_description": "Senior Python engineer"})
    assert result["evaluation_failed"] is False
    assert result["match_score"] == 100.0 and result["attempt_count"] == 1
    assert "2020-01 to 2024-06" in result["candidate_summary"]
    assert "B.S. in Computer Science from MIT (2020)" in build_candidate_summary(PROFILE)

    with patch.object(settings, "MOCK_AI", True):
        mock_res = await app_graph.ainvoke({"parsed_json": PROFILE, "job_description": "Python engineer"})
    assert mock_res["evaluation_failed"] is False and mock_res["match_score"] == 75.0


@pytest.mark.asyncio
async def test_agent_workflow_input_guards_and_retry_policy():
    with patch("app.core.ai.factory.get_llm_provider") as factory:
        assert (await app_graph.ainvoke({"parsed_json": {}, "job_description": "Python"}))["evaluation_failed"] is True
        assert (await app_graph.ainvoke({"parsed_json": PROFILE, "job_description": "   "}))["evaluation_failed"] is True
        factory.assert_not_called()

    # One malformed JSON retries and recovers; two malformed JSONs stop; provider error never retries
    provider = AsyncMock()
    provider.generate.side_effect = ["not JSON", '{"score": 76, "reasoning": "Recovered."}']
    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        recovered = await app_graph.ainvoke({"parsed_json": PROFILE, "job_description": "Python"})
    assert recovered["evaluation_failed"] is False and recovered["match_score"] == 76.0 and provider.generate.await_count == 2

    provider.reset_mock()
    provider.generate.side_effect = None
    provider.generate.return_value = "still invalid"
    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        stopped = await app_graph.ainvoke({"parsed_json": PROFILE, "job_description": "Python"})
    assert stopped["evaluation_failed"] is True and stopped["attempt_count"] == 2 and provider.generate.await_count == 2

    provider.reset_mock()
    provider.generate.side_effect = RuntimeError("down")
    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        err = await app_graph.ainvoke({"parsed_json": PROFILE, "job_description": "Python"})
    assert err["evaluation_failed"] is True and err["retryable_error"] is False and provider.generate.await_count == 1


@pytest.mark.asyncio
@patch("app.services.ats.get_llm_provider")
async def test_ats_service_validates_and_rejects_bad_llm_output(mock_get_llm):
    _ats_cache.clear()
    mock_llm = MagicMock()
    mock_llm.generate = AsyncMock(return_value='Note: {"score": 91.5, "formatting_feedback": "Clean", "skills_feedback": "Good", "completeness_feedback": "Ok", "suggestions": ["Add metrics"]}')
    mock_get_llm.return_value = mock_llm
    assert (await ATSService().generate_ats_feedback({"name": "Alice"}))["score"] == 91.5

    _ats_cache.clear()
    mock_llm.generate = AsyncMock(return_value='{"score": "not-a-number"}')
    with pytest.raises(ATSGenerationError):
        await ATSService().generate_ats_feedback({"name": "Alice"})


def test_ats_combined_lazy_persistence_and_force_refresh_warnings():
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {register_and_login(client, f'ats-{uuid.uuid4()}@example.com')}"}

        # 1. Combined upload saves ATS feedback (0 extra ATSService calls) and overwrites LLM-spoofed deterministic fields
        fake_parser = MagicMock()
        fake_parser.parse.return_value = (
            "Jane Doe Python Developer",
            {"format": "pdf", "page_count": 1, "word_count": 40, "multi_column": True},
        )
        initial_ats = {
            "score": 70.0,
            "deterministic_score": 99.0,
            "formatting_feedback": "Good",
            "skills_feedback": "Solid",
            "completeness_feedback": "Missing phone",
            "suggestions": ["Use standard headings."],
            "parsability_warnings": ["LLM hallucinated warning should be ignored."],
        }
        with patch("app.api.endpoints.resumes.ParserFactory.get_parser", return_value=fake_parser):
            combo_id = upload_sample_resume(
                client,
                headers,
                llm_payload=json.dumps({
                    "profile": {"name": "Jane", "contact": {"email": "j@example.com"}, "skills": {"hard_skills": ["Python"], "soft_skills": []}},
                    "ats_feedback": initial_ats,
                }),
            )
        with patch("app.api.endpoints.resumes.ATSService") as mock_ats_cls:
            cached = client.post(f"/api/v1/resumes/{combo_id}/ats-feedback", headers=headers)
            assert cached.status_code == 200 and cached.json()["score"] == 70.0
            assert cached.json()["deterministic_score"] != 99.0
            assert not any("hallucinated" in w for w in cached.json()["parsability_warnings"])
            assert any("Multi-column PDF layout" in w for w in cached.json()["parsability_warnings"])
            mock_ats_cls.assert_not_called()

        # 2. ?force=true bypasses cache, preserves PDF/DOCX layout warning, drops stale content warning
        refreshed_ats = {
            "score": 82.0,
            "formatting_feedback": "Clean",
            "skills_feedback": "Strong",
            "completeness_feedback": "Complete",
            "suggestions": ["Keep concise bullets."],
            "parsability_warnings": ["Few or no quantifiable impact metrics (%, $, counts) detected."],
        }
        with patch("app.api.endpoints.resumes.ATSService") as mock_ats_cls:
            mock_ats = MagicMock()
            mock_ats.generate_ats_feedback = AsyncMock(return_value=refreshed_ats)
            mock_ats_cls.return_value = mock_ats
            forced = client.post(f"/api/v1/resumes/{combo_id}/ats-feedback?force=true", headers=headers)
            assert forced.status_code == 200 and forced.json()["score"] == 82.0
            warnings = forced.json()["parsability_warnings"]
            assert any("Multi-column PDF layout" in w for w in warnings)
            assert not any("Missing phone number" in w for w in warnings)
            assert any("quantifiable impact metrics" in w for w in warnings)

        # 3. Lazy ATS (missing at upload) persists after first request
        lazy_id = upload_sample_resume(client, headers)
        with patch("app.api.endpoints.resumes.ATSService") as mock_ats_cls:
            mock_ats = MagicMock()
            mock_ats.generate_ats_feedback = AsyncMock(return_value=refreshed_ats)
            mock_ats_cls.return_value = mock_ats
            assert client.post(f"/api/v1/resumes/{lazy_id}/ats-feedback", headers=headers).status_code == 200
            assert client.post(f"/api/v1/resumes/{lazy_id}/ats-feedback", headers=headers).status_code == 200
            mock_ats.generate_ats_feedback.assert_awaited_once()


def test_ats_force_bypasses_service_cache_and_hits_do_not_charge_quota():
    _ats_cache.clear()
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {register_and_login(client, f'ats-cache-{uuid.uuid4()}@example.com')}"}
        pdf = make_pdf("Alice Backend Engineer")
        first = upload_sample_resume(client, headers, pdf_bytes=pdf)
        second = upload_sample_resume(client, headers, pdf_bytes=pdf)
        payload = {
            "score": 70, "formatting_feedback": "Good", "skills_feedback": "Good",
            "completeness_feedback": "Good", "suggestions": ["Add metrics"],
        }
        endpoint = "/api/v1/resumes/{}/ats-feedback"
        with patch("app.services.ats.get_llm_provider") as factory, \
             patch("app.api.endpoints.resumes._check_daily_ai_budget") as check, \
             patch("app.api.endpoints.resumes._consume_daily_ai_budget") as consume:
            generate = AsyncMock(side_effect=[json.dumps(payload), json.dumps({**payload, "score": 90})])
            factory.return_value.generate = generate

            assert client.post(endpoint.format(first), headers=headers).json()["score"] == 70
            # The second resume has identical evidence but no persisted feedback.
            assert client.post(endpoint.format(second), headers=headers).json()["score"] == 70
            generate.assert_awaited_once()
            check.assert_called_once()
            consume.assert_called_once()

            assert client.post(endpoint.format(second) + "?force=true", headers=headers).json()["score"] == 90
            assert client.post(endpoint.format(second), headers=headers).json()["score"] == 90
            assert generate.await_count == check.call_count == consume.call_count == 2


def test_batch_jd_and_bullet_edge_cases():
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {register_and_login(client, f'batch-{uuid.uuid4()}@example.com')}"}
        resume_id = upload_sample_resume(client, headers, pdf_bytes=make_pdf("Alice Python FastAPI"))

        # 1-based indices preserve distinct items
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
            assert [r["match_score"] for r in resp.json()["results"]] == [88.0, 42.0]

        # NaN score returns 503 instead of clamping to 100.0
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = '{"results": [{"index": 0, "score": NaN, "reasoning": "Bad"}]}'
            mock_get_llm.return_value = mock_llm
            assert client.post(
                f"/api/v1/resumes/{resume_id}/match-jds",
                json={"job_descriptions": ["Go Engineer"]},
                headers=headers,
            ).status_code == 503

        # Oversized batch item rejected 422; provider crash on bullet returns 503
        assert client.post(
            f"/api/v1/resumes/{resume_id}/match-jds",
            json={"job_descriptions": ["x" * 10001]},
            headers=headers,
        ).status_code == 422
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm:
            mock_llm = AsyncMock()
            mock_llm.generate.side_effect = RuntimeError("down")
            mock_get_llm.return_value = mock_llm
            assert client.post(
                f"/api/v1/resumes/{resume_id}/optimize-bullet",
                json={"bullet_point": "Built services"},
                headers=headers,
            ).status_code == 503
