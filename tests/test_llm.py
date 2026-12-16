import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from app.core.ai.base import LLMProvider
from app.core.ai.providers.gemini import GeminiProvider
from app.core.ai.factory import get_llm_provider

from app.core.ai.providers.groq import GroqProvider

def test_provider_subclass():
    # Verify that providers implement LLMProvider
    assert issubclass(GeminiProvider, LLMProvider)
    assert issubclass(GroqProvider, LLMProvider)

def test_get_llm_provider():
    # Test factory instantiation
    gemini_prov = get_llm_provider("gemini")
    assert isinstance(gemini_prov, GeminiProvider)
    
    groq_prov = get_llm_provider("groq")
    assert isinstance(groq_prov, GroqProvider)
    
    with pytest.raises(ValueError):
        get_llm_provider("ollama")
        
    with pytest.raises(ValueError):
        get_llm_provider("unknown")

@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_gemini_generate_mock(mock_post):
    # Mock Response
    from unittest.mock import MagicMock
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json = MagicMock(return_value={
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": "Hello, I am Gemini."
                        }
                    ]
                }
            }
        ]
    })
    mock_post.return_value = mock_response

    provider = GeminiProvider(api_key="fake-key", model="gemini-1.5-flash")
    response = await provider.generate(
        prompt="Hi",
        system_prompt="You are a helpful assistant",
        temperature=0.0
    )

    assert response == "Hello, I am Gemini."
    mock_post.assert_called_once()
    
    # Assert API key is sent via header (not in the URL query string)
    called_url = mock_post.call_args[0][0]
    assert "key=" not in called_url
    assert "models/gemini-1.5-flash:generateContent" in called_url
    
    called_kwargs = mock_post.call_args[1]
    assert called_kwargs["headers"]["x-goog-api-key"] == "fake-key"
    assert called_kwargs["json"]["contents"][0]["parts"][0]["text"] == "Hi"
    assert called_kwargs["json"]["systemInstruction"]["parts"][0]["text"] == "You are a helpful assistant"
    assert called_kwargs["json"]["generationConfig"]["temperature"] == 0.0


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_gemini_generate_with_schema(mock_post):
    from unittest.mock import MagicMock

    schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "sub": {
                "type": "object",
                "properties": {"val": {"type": "integer"}},
            },
        },
    }

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json = MagicMock(return_value={
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": '{"name": "test", "sub": {"val": 123}}'
                        }
                    ]
                }
            }
        ]
    })
    mock_post.return_value = mock_response

    provider = GeminiProvider(api_key="fake-key", model="gemini-1.5-flash")
    response = await provider.generate(
        prompt="Hi",
        response_schema=schema
    )

    assert response == '{"name": "test", "sub": {"val": 123}}'
    mock_post.assert_called_once()

    called_kwargs = mock_post.call_args[1]
    config = called_kwargs["json"]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    # Plain dict schemas pass through verbatim (Gemini's OpenAPI subset)
    assert config["responseSchema"] == schema


def test_gemini_payload_passes_dict_schema_verbatim():
    """
    Gemini's responseSchema accepts plain JSON Schema dicts; they must be
    sent unchanged (no Pydantic serialization, no dereferencing).
    """
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
    }

    provider = GeminiProvider(api_key="fake-key", model="gemini-1.5-flash")
    payload = provider._prepare_payload(
        prompt="Extract profile",
        response_schema=schema,
    )
    assert payload["generationConfig"]["responseSchema"] == schema


def test_gemini_payload_rejects_pydantic_schema_class():
    """
    Pydantic model schemas embed anyOf/type-array unions and $defs that
    Gemini rejects. Providers must refuse them at the boundary instead of
    sending an invalid payload.
    """
    from app.schemas.resume import ResumeSchema

    provider = GeminiProvider(api_key="fake-key", model="gemini-1.5-flash")
    with pytest.raises(ValueError, match="plain dict"):
        provider._prepare_payload(
            prompt="Extract profile",
            response_schema=ResumeSchema,
        )


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_groq_generate_mock(mock_post):
    from unittest.mock import MagicMock
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json = MagicMock(return_value={
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "Hello, I am Groq Llama."
                }
            }
        ]
    })
    mock_post.return_value = mock_response

    provider = GroqProvider(api_key="fake-groq-key", model="llama-3.1-8b-instant")
    response = await provider.generate(
        prompt="Hi",
        system_prompt="Assistant prompt",
        temperature=0.7
    )

    assert response == "Hello, I am Groq Llama."
    mock_post.assert_called_once()

    called_url = mock_post.call_args[0][0]
    assert called_url == "https://api.groq.com/openai/v1/chat/completions"
    
    headers = mock_post.call_args[1]["headers"]
    assert headers["Authorization"] == "Bearer fake-groq-key"

    called_json = mock_post.call_args[1]["json"]
    assert called_json["model"] == "llama-3.1-8b-instant"
    assert called_json["messages"][0]["role"] == "system"
    assert called_json["messages"][0]["content"] == "Assistant prompt"
    assert called_json["messages"][1]["role"] == "user"
    assert called_json["messages"][1]["content"] == "Hi"
    assert called_json["temperature"] == 0.7
    assert called_json["max_completion_tokens"] == 2048
    assert "reasoning_effort" not in called_json


@pytest.mark.asyncio
async def test_retry_respects_short_server_retry_after():
    """429 retry timing should honor Groq's retry-after header."""
    import httpx
    from app.core.http import execute_with_retry

    response = httpx.Response(
        429,
        headers={"retry-after": "3"},
        request=httpx.Request("POST", "https://api.groq.com/test"),
    )
    attempts = 0

    async def operation(_client):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.HTTPStatusError("limited", request=response.request, response=response)
        return "ok"

    with patch("app.core.http.get_http_client", new=AsyncMock(return_value=MagicMock())):
        with patch("app.core.http.asyncio.sleep", new=AsyncMock()) as sleep:
            result = await execute_with_retry(operation, max_retries=1, initial_delay=1.0)

    assert result == "ok"
    sleep.assert_awaited_once_with(3.0)


def test_get_llm_provider_returns_mock_in_mock_mode():
    """MOCK_AI mode must route through the offline MockProvider."""
    from app.core.ai.providers.mock import MockProvider
    from app.core.ai import factory

    with patch.object(factory.settings, "MOCK_AI", True):
        assert isinstance(get_llm_provider("gemini"), MockProvider)
        assert isinstance(get_llm_provider("groq"), MockProvider)
        assert isinstance(get_llm_provider(), MockProvider)


@pytest.mark.asyncio
async def test_mock_provider_returns_canned_json_for_schema():
    """The mock provider must answer any schema the app actually uses."""
    from app.core.ai.providers.mock import MockProvider
    from app.core.ai.prompts import (
        RESUME_EXTRACTION_SCHEMA,
        ATS_FEEDBACK_SCHEMA,
        EVALUATOR_SCHEMA,
        BULLET_OPTIMIZATION_SCHEMA,
    )
    from app.core.ai.utils import extract_json

    provider = MockProvider()

    profile = extract_json(await provider.generate("x", response_schema=RESUME_EXTRACTION_SCHEMA))
    assert profile["name"] == "Jane Doe (Mocked)"
    assert profile["skills"]["hard_skills"] == ["Python", "FastAPI", "SQL", "Docker"]

    ats = extract_json(await provider.generate("x", response_schema=ATS_FEEDBACK_SCHEMA))
    assert ats["score"] == 85.0
    assert isinstance(ats["suggestions"], list)

    evaluator = extract_json(await provider.generate("x", response_schema=EVALUATOR_SCHEMA))
    assert evaluator["score"] == 75.0

    bullet = extract_json(await provider.generate("x", response_schema=BULLET_OPTIMIZATION_SCHEMA))
    assert len(bullet["optimized_variations"]) == 3

    # Chat (no schema) falls back to a plain-text mock answer
    assert "Mock response" in await provider.generate("what is my experience?")


@pytest.mark.asyncio
async def test_mock_provider_never_requires_api_keys():
    """MockProvider must be constructible and usable without any API keys."""
    from app.core.ai.providers.mock import MockProvider

    provider = MockProvider()
    assert "Mock response" in await provider.generate("hi")


def test_openrouter_provider_factory_and_subclass():
    from app.core.ai.providers.openrouter import OpenRouterProvider

    assert issubclass(OpenRouterProvider, LLMProvider)
    assert isinstance(get_llm_provider("openrouter"), OpenRouterProvider)


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_openrouter_generate_free_json_object_and_fallbacks(mock_post):
    from app.core.ai.providers.openrouter import OpenRouterProvider
    from app.core.ai.prompts import EVALUATOR_SCHEMA, SCHEMA_GUIDANCE

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.headers = {"x-ratelimit-remaining": "49"}
    mock_response.json = MagicMock(return_value={
        "model": "google/gemma-3-27b-it:free",
        "choices": [{"message": {"content": '```json\n{"score": 82, "reasoning": "Strong fit"}\n```'}}],
        "usage": {"prompt_tokens": 15, "completion_tokens": 12, "total_tokens": 27},
    })
    mock_post.return_value = mock_response

    provider = OpenRouterProvider(
        api_key="or-test-key",
        model="google/gemma-3-27b-it:free",
        fallback_models=["meta-llama/llama-3.3-70b-instruct:free", "openrouter/free"],
        strict_json_schema=False,
    )
    out = await provider.generate(
        prompt="Evaluate candidate",
        system_prompt="Return JSON.",
        response_schema=EVALUATOR_SCHEMA,
    )

    assert out == '{"score": 82, "reasoning": "Strong fit"}'
    called_kwargs = mock_post.call_args[1]
    assert called_kwargs["headers"]["Authorization"] == "Bearer or-test-key"
    payload = called_kwargs["json"]
    assert payload["models"] == [
        "google/gemma-3-27b-it:free",
        "meta-llama/llama-3.3-70b-instruct:free",
        "openrouter/free",
    ]
    assert payload["response_format"] == {"type": "json_object"}
    assert SCHEMA_GUIDANCE in payload["messages"][-1]["content"]
    assert "provider" not in payload


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_openrouter_strict_schema_mode_requires_parameters(mock_post):
    from app.core.ai.providers.openrouter import OpenRouterProvider
    from app.core.ai.prompts import EVALUATOR_SCHEMA

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.headers = {}
    mock_response.json = MagicMock(return_value={
        "choices": [{"message": {"content": '{"score": 90, "reasoning": "Match"}'}}],
    })
    mock_post.return_value = mock_response

    provider = OpenRouterProvider(
        api_key="or-test-key",
        model="openai/gpt-4o-mini",
        fallback_models=[],
        strict_json_schema=True,
    )
    await provider.generate(prompt="Evaluate", response_schema=EVALUATOR_SCHEMA)

    payload = mock_post.call_args[1]["json"]
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert payload["provider"] == {"require_parameters": True}


@pytest.mark.asyncio
async def test_retry_fails_fast_on_daily_quota_429():
    import httpx
    from app.core.http import execute_with_retry

    response = httpx.Response(
        429,
        headers={"x-ratelimit-remaining": "0"},
        text='{"error":{"message":"Rate limit exceeded: free-models-per-day."}}',
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )
    attempts = 0

    async def operation(_client):
        nonlocal attempts
        attempts += 1
        raise httpx.HTTPStatusError("daily limit", request=response.request, response=response)

    with patch("app.core.http.get_http_client", new=AsyncMock(return_value=MagicMock())), \
         patch("app.core.http.asyncio.sleep", new=AsyncMock()) as sleep:
        with pytest.raises(httpx.HTTPStatusError):
            await execute_with_retry(operation, max_retries=3, initial_delay=1.0)

    assert attempts == 1
    sleep.assert_not_awaited()


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_openrouter_uses_fast_chat_model_and_capped_tokens_when_no_schema(mock_post):
    from app.core.ai.providers.openrouter import OpenRouterProvider
    from app.core.config import settings

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.headers = {}
    mock_response.json = MagicMock(return_value={
        "model": "nvidia/nemotron-3.5-lightning:free",
        "choices": [{"message": {"content": "Python and FastAPI."}, "finish_reason": "stop"}],
        "usage": {},
    })
    mock_post.return_value = mock_response

    with patch.object(settings, "OPENROUTER_API_KEY", "or-key"), \
         patch.object(settings, "OPENROUTER_MODEL", "nvidia/nemotron-3.5-super-vl:free"), \
         patch.object(settings, "OPENROUTER_CHAT_MODEL", "nvidia/nemotron-3.5-lightning:free"), \
         patch.object(settings, "OPENROUTER_REASONING_MAX_TOKENS", 512):
        provider = OpenRouterProvider()
        answer = await provider.generate(prompt="What are my skills?")

    assert answer == "Python and FastAPI."
    payload = mock_post.call_args[1]["json"]
    assert payload["model"] == "nvidia/nemotron-3.5-lightning:free"
    assert payload["max_tokens"] == 1024
    assert payload["reasoning"] == {"max_tokens": 128, "exclude": True}

