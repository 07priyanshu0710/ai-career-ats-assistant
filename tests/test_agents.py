from unittest.mock import AsyncMock, patch

import pytest

from app.agents.workflow import app_graph
from app.core.config import settings


PROFILE = {
    "name": "Alice Vance",
    "contact": {"email": "alice@example.com"},
    "skills": {
        "hard_skills": ["Python", "FastAPI", "SQL"],
        "soft_skills": ["Communication"],
    },
    "experience": [
        {
            "job_title": "Backend Engineer",
            "company": "TechCorp",
            "description": "Built asynchronous APIs",
        }
    ],
    "education": [{"degree": "B.S. Computer Science", "institution": "MIT"}],
}


def _state(profile=PROFILE, job_description="Senior Python API engineer"):
    return {
        "parsed_json": profile,
        "job_description": job_description,
    }


@pytest.mark.asyncio
async def test_agent_workflow_success_path():
    provider = AsyncMock()
    provider.generate.return_value = '{"score": 84, "reasoning": "Strong Python and API evidence."}'

    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        result = await app_graph.ainvoke(_state())

    assert result["evaluation_failed"] is False
    assert result["match_score"] == 84.0
    assert result["evaluation_reasoning"] == "Strong Python and API evidence."
    assert result["attempt_count"] == 1
    assert "Technical Skills: Python, FastAPI, SQL" in result["candidate_summary"]
    provider.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_agent_workflow_rejects_missing_evidence_before_llm():
    with patch("app.core.ai.factory.get_llm_provider") as factory:
        result = await app_graph.ainvoke(_state(profile={}))

    assert result["evaluation_failed"] is True
    assert "no evaluable evidence" in result["validation_errors"][0]
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_agent_workflow_rejects_missing_job_description_before_llm():
    with patch("app.core.ai.factory.get_llm_provider") as factory:
        result = await app_graph.ainvoke(_state(job_description="   "))

    assert result["evaluation_failed"] is True
    assert "Job description is missing" in result["validation_errors"]
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_agent_workflow_retries_one_malformed_evaluation():
    provider = AsyncMock()
    provider.generate.side_effect = [
        "not valid JSON",
        '{"score": 76, "reasoning": "Relevant backend experience."}',
    ]

    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        result = await app_graph.ainvoke(_state())

    assert result["evaluation_failed"] is False
    assert result["match_score"] == 76.0
    assert result["attempt_count"] == 2
    assert provider.generate.await_count == 2


@pytest.mark.asyncio
async def test_agent_workflow_stops_after_second_malformed_evaluation():
    provider = AsyncMock()
    provider.generate.return_value = "not valid JSON"

    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        result = await app_graph.ainvoke(_state())

    assert result["evaluation_failed"] is True
    assert result["match_score"] == 0.0
    assert result["attempt_count"] == 2
    assert "Invalid structured evaluation" in result["validation_errors"][0]
    assert provider.generate.await_count == 2


@pytest.mark.asyncio
async def test_agent_workflow_does_not_retry_provider_failure():
    provider = AsyncMock()
    provider.generate.side_effect = RuntimeError("provider unavailable")

    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        result = await app_graph.ainvoke(_state())

    assert result["evaluation_failed"] is True
    assert result["retryable_error"] is False
    assert result["attempt_count"] == 1
    provider.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_agent_workflow_clamps_score():
    provider = AsyncMock()
    provider.generate.return_value = '{"score": 140, "reasoning": "Strong evidence."}'

    with patch("app.core.ai.factory.get_llm_provider", return_value=provider):
        result = await app_graph.ainvoke(_state())

    assert result["match_score"] == 100.0


@pytest.mark.asyncio
async def test_agent_workflow_mock_mode_uses_mock_provider():
    with patch.object(settings, "MOCK_AI", True):
        result = await app_graph.ainvoke(_state())

    assert result["evaluation_failed"] is False
    assert result["match_score"] == 75.0
    assert "Mock evaluation" in result["evaluation_reasoning"]
