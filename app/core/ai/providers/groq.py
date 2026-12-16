import json
import logging
from typing import Any, Dict, List
import httpx
from app.core.ai.base import LLMProvider
from app.core.ai.prompts import SCHEMA_GUIDANCE
from app.core.ai.utils import (
    clean_json_response,
    close_schema_objects,
    get_concurrency_gate,
    supports_strict_schema,
)
from app.core.config import settings

logger = logging.getLogger(__name__)

_GPT_OSS_STRUCTURED_MODELS = {
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
}


class GroqProvider(LLMProvider):
    """
    Concrete implementation of LLMProvider for the Groq Developer API.
    Uses Groq's OpenAI-compatible Chat Completions endpoint. GPT-OSS models
    receive native JSON Schema and reasoning controls; other models retain the
    portable JSON-object fallback.
    """

    def __init__(self, api_key: str = None, model: str = None):
        self.api_key = api_key or settings.GROQ_API_KEY
        self.model = model or settings.GROQ_MODEL
        self.base_url = "https://api.groq.com/openai/v1/chat/completions"

    def _prepare_messages(self, prompt: str, system_prompt: str = None) -> List[Dict[str, str]]:
        if system_prompt and self.model in _GPT_OSS_STRUCTURED_MODELS:
            # Groq recommends putting GPT-OSS instructions in the user message.
            # Keep the stable instruction prefix first so automatic prompt
            # caching can reuse it while the task-specific content changes.
            return [{
                "role": "user",
                "content": (
                    f"Instructions:\n{system_prompt}\n\n"
                    f"Task input:\n{prompt}"
                ),
            }]
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return messages

    async def generate(
        self,
        prompt: str,
        system_prompt: str = None,
        temperature: float = 0.0,
        response_schema: Any = None,
        **kwargs: Any
    ) -> str:
        if not self.api_key:
            raise ValueError("GROQ_API_KEY is not set. Please provide it in your configuration.")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        # GPT-OSS supports native JSON Schema mode. Use strict constrained
        # decoding when the shared schema already marks every property as
        # required; otherwise use best-effort schema mode and keep application
        # validation as the final boundary.
        response_format = None
        if response_schema is not None:
            if not isinstance(response_schema, dict):
                raise ValueError(
                    "response_schema must be a plain dict matching the OpenAPI "
                    "subset accepted by Gemini's responseSchema (no Pydantic "
                    "classes, $defs, anyOf, or type arrays). See app/core/ai/prompts.py."
                )
            if self.model in _GPT_OSS_STRUCTURED_MODELS:
                strict = supports_strict_schema(response_schema)
                schema = (
                    close_schema_objects(response_schema)
                    if strict
                    else response_schema
                )
                response_format = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "assistant_response",
                        "strict": strict,
                        "schema": schema,
                    },
                }
            else:
                response_format = {"type": "json_object"}
                prompt += f"\n\n{SCHEMA_GUIDANCE}{json.dumps(response_schema)}"

        messages = self._prepare_messages(prompt, system_prompt)

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            **kwargs
        }
        payload.setdefault(
            "max_completion_tokens",
            settings.GROQ_MAX_COMPLETION_TOKENS,
        )
        if self.model in _GPT_OSS_STRUCTURED_MODELS:
            payload.setdefault("reasoning_effort", settings.GROQ_REASONING_EFFORT)
            # Reasoning is not presented to users or consumed by JSON parsers.
            # Excluding the field also prevents accidental chain-of-thought logs.
            payload.setdefault("include_reasoning", False)
        if response_format:
            payload["response_format"] = response_format

        async def _do_post(client: httpx.AsyncClient):
            response = await client.post(self.base_url, headers=headers, json=payload)
            response.raise_for_status()
            return response

        from app.core.http import execute_with_retry
        try:
            async with get_concurrency_gate("groq", settings.GROQ_MAX_CONCURRENCY):
                response = await execute_with_retry(_do_post)
        except httpx.HTTPStatusError as e:
            raise RuntimeError(f"Groq API error (status {e.response.status_code}): {e.response.text}") from e

        data = response.json()
        usage = data.get("usage", {})
        prompt_details = usage.get("prompt_tokens_details", {}) or {}
        logger.debug(
            "Groq usage model=%s prompt=%s cached=%s completion=%s total=%s remaining_rpd=%s remaining_tpm=%s",
            self.model,
            usage.get("prompt_tokens"),
            prompt_details.get("cached_tokens", 0),
            usage.get("completion_tokens"),
            usage.get("total_tokens"),
            response.headers.get("x-ratelimit-remaining-requests"),
            response.headers.get("x-ratelimit-remaining-tokens"),
        )
        try:
            message = data["choices"][0]["message"]
            raw_text = message.get("content") or ""
            return clean_json_response(raw_text)
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"Unexpected response structure from Groq API: {data}") from e
