import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.core.ai.prompts import (
    JSON_ONLY_RULE,
    NO_FABRICATION_RULE,
    SCHEMA_GUIDANCE,
    EVALUATOR_SCHEMA,
    ats_feedback_system_prompt,
    ats_feedback_user_prompt,
    bullet_optimizer_system_prompt,
    evaluator_system_prompt,
    evaluator_user_prompt,
    rag_chat_system_prompt,
    rag_chat_user_prompt,
    resume_extraction_system_prompt,
    resume_extraction_user_prompt,
)


def test_json_only_rule_in_all_json_system_prompts():
    for prompt in (
        resume_extraction_system_prompt(),
        ats_feedback_system_prompt(),
        evaluator_system_prompt(),
    ):
        assert JSON_ONLY_RULE in prompt


def test_no_fabrication_rule_in_extraction():
    assert NO_FABRICATION_RULE in resume_extraction_system_prompt()


def test_bullet_optimizer_uses_unresolved_metric_placeholders():
    prompt = bullet_optimizer_system_prompt()
    assert "Never invent numerical results" in prompt
    assert "[X%]" in prompt


def test_user_prompts_delimit_untrusted_data():
    extraction = resume_extraction_user_prompt("raw resume text")
    assert "<resume_text>" in extraction and "raw resume text" in extraction

    ats = ats_feedback_user_prompt(resume_summary="summary", raw_text="raw text")
    assert "<structured_profile>" in ats and "<raw_text>" in ats

    rag = rag_chat_user_prompt(context_string="ctx", query="q")
    assert "<context>" in rag and "<query>" in rag

    evaluator = evaluator_user_prompt(job_description="jd", candidate_summary="summary")
    assert "<job_description>" in evaluator and "<candidate_profile>" in evaluator



def test_rag_system_prompt_has_grounded_answer_instruction():
    prompt = rag_chat_system_prompt()
    assert "I cannot find the answer in the uploaded candidate profile." in prompt


def test_user_prompts_truncate_unbounded_inputs():
    """Untrusted inputs must be bounded to protect provider context windows."""
    long_text = "x" * 100000

    extraction = resume_extraction_user_prompt(long_text)
    assert "x" * 16000 in extraction
    assert "x" * 16001 not in extraction

    evaluator = evaluator_user_prompt(job_description=long_text, candidate_summary="summary")
    assert "x" * 10000 in evaluator
    assert "x" * 10001 not in evaluator

    ats = ats_feedback_user_prompt(resume_summary="summary", raw_text=long_text)
    assert "x" * 4000 in ats
    assert "x" * 4001 not in ats



@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_gpt_oss_uses_native_best_effort_json_schema(mock_post):
    """Optional schemas use GPT-OSS native best-effort JSON Schema mode."""
    from app.core.ai.providers.groq import GroqProvider

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json = MagicMock(return_value={
        "choices": [{"message": {"role": "assistant", "content": '{"name": "x"}'}}]
    })
    mock_post.return_value = mock_response

    provider = GroqProvider(api_key="fake-groq-key")
    await provider.generate(
        prompt="Extract the name",
        system_prompt="Extract only supported facts.",
        response_schema={"type": "object", "properties": {"name": {"type": "string"}}},
    )

    called_json = mock_post.call_args[1]["json"]
    user_content = called_json["messages"][0]["content"]
    assert len(called_json["messages"]) == 1
    assert called_json["messages"][0]["role"] == "user"
    assert user_content.startswith("Instructions:\nExtract only supported facts.")
    assert "Task input:\nExtract the name" in user_content
    assert SCHEMA_GUIDANCE not in user_content
    assert called_json["response_format"]["type"] == "json_schema"
    assert called_json["response_format"]["json_schema"]["strict"] is False
    assert called_json["reasoning_effort"] == "low"
    assert called_json["include_reasoning"] is False
    assert called_json["max_completion_tokens"] == 2048


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_gpt_oss_uses_strict_schema_when_all_fields_required(mock_post):
    """Fully required schemas are closed recursively and sent in strict mode."""
    from app.core.ai.providers.groq import GroqProvider

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.headers = {}
    mock_response.json = MagicMock(return_value={
        "choices": [{"message": {"role": "assistant", "content": '{"score": 80, "reasoning": "Good fit"}'}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
    })
    mock_post.return_value = mock_response

    provider = GroqProvider(api_key="fake-groq-key", model="openai/gpt-oss-20b")
    await provider.generate(prompt="Evaluate", response_schema=EVALUATOR_SCHEMA)

    response_format = mock_post.call_args[1]["json"]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"]["additionalProperties"] is False
