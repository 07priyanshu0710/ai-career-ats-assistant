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
    validate_response_schema,
)
from app.core.config import settings
from app.core.http import execute_with_retry

logger = logging.getLogger(__name__)


class OpenRouterProvider(LLMProvider):
    """
    LLMProvider for OpenRouter's OpenAI-compatible Chat Completions API.

    Designed for free-tier reliability:
    - Passes an ordered `models` fallback list so upstream `:free` failover happens
      inside a single API request instead of burning extra retries.
    - Defaults to portable JSON guidance + `json_object` mode with Pydantic
      validation at the application boundary, avoiding strict `json_schema`
      rejections on `:free` endpoints.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        fallback_models: List[str] | None = None,
        strict_json_schema: bool | None = None,
    ):
        self.api_key = api_key or settings.OPENROUTER_API_KEY
        self._explicit_model = model is not None
        self.model = model or settings.OPENROUTER_MODEL
        self.fallback_models = (
            list(fallback_models)
            if fallback_models is not None
            else list(settings.OPENROUTER_FALLBACK_MODELS)
        )
        self.strict_json_schema = (
            settings.OPENROUTER_STRICT_JSON_SCHEMA
            if strict_json_schema is None
            else strict_json_schema
        )
        self.base_url = "https://openrouter.ai/api/v1/chat/completions"

    def _build_headers(self) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if settings.OPENROUTER_SITE_URL:
            headers["HTTP-Referer"] = settings.OPENROUTER_SITE_URL
        if settings.OPENROUTER_APP_NAME:
            headers["X-Title"] = settings.OPENROUTER_APP_NAME
        return headers

    def _build_model_route(self, primary_model: str) -> List[str]:
        ordered = [primary_model, *self.fallback_models]
        # OpenRouter accepts at most 3 models in the fallback routing list.
        return list(dict.fromkeys(m.strip() for m in ordered if m and m.strip()))[:3]

    async def generate(
        self,
        prompt: str,
        system_prompt: str = None,
        temperature: float = 0.0,
        response_schema: Any = None,
        **kwargs: Any,
    ) -> str:
        if not self.api_key:
            raise ValueError(
                "OPENROUTER_API_KEY is not set. Please provide it in your configuration."
            )

        response_format = None
        use_require_parameters = False
        if response_schema is not None:
            validate_response_schema(response_schema)
            if self.strict_json_schema:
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
                use_require_parameters = True
            else:
                response_format = {"type": "json_object"}
                prompt = (
                    f"{prompt}\n\n{SCHEMA_GUIDANCE}"
                    f"{json.dumps(response_schema, separators=(',', ':'))}"
                )

        messages: List[Dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        primary_model = (
            settings.OPENROUTER_CHAT_MODEL
            if response_schema is None
            and not self._explicit_model
            and settings.OPENROUTER_CHAT_MODEL
            else self.model
        )

        payload: Dict[str, Any] = {
            "model": primary_model,
            "messages": messages,
            "temperature": temperature,
            **kwargs,
        }
        models_route = self._build_model_route(primary_model)
        if len(models_route) > 1:
            payload["models"] = models_route
        default_max_tokens = (
            min(settings.OPENROUTER_MAX_TOKENS, 1024)
            if response_schema is None
            else settings.OPENROUTER_MAX_TOKENS
        )
        payload.setdefault("max_tokens", default_max_tokens)
        reasoning_cap = (
            min(settings.OPENROUTER_REASONING_MAX_TOKENS, 128)
            if response_schema is None
            else settings.OPENROUTER_REASONING_MAX_TOKENS
        )
        payload.setdefault(
            "reasoning",
            {"max_tokens": reasoning_cap, "exclude": True},
        )
        if response_format is not None:
            payload["response_format"] = response_format
        if use_require_parameters:
            payload.setdefault("provider", {"require_parameters": True})

        headers = self._build_headers()

        async def _do_post(client: httpx.AsyncClient):
            response = await client.post(self.base_url, headers=headers, json=payload)
            response.raise_for_status()
            return response

        try:
            async with get_concurrency_gate("openrouter", settings.OPENROUTER_MAX_CONCURRENCY):
                # Keep retries conservative (1 retry) so free-tier daily quota
                # is not consumed by repeated failed attempts.
                try:
                    response = await execute_with_retry(_do_post, max_retries=1)
                except httpx.HTTPStatusError as first_err:
                    # Many :free OpenRouter endpoints reject response_format or
                    # provider.require_parameters with HTTP 400. Retry once with
                    # prompt-guided JSON only so extract_json can parse the output.
                    if first_err.response.status_code == 400 and "response_format" in payload:
                        logger.warning(
                            "OpenRouter returned 400 with response_format; retrying once without response_format."
                        )
                        payload = dict(payload)
                        payload.pop("response_format", None)
                        if use_require_parameters:
                            payload.pop("provider", None)
                            if response_schema is not None:
                                retry_messages = [dict(m) for m in messages]
                                retry_messages[-1]["content"] = (
                                    f"{retry_messages[-1]['content']}\n\n{SCHEMA_GUIDANCE}"
                                    f"{json.dumps(response_schema, separators=(',', ':'))}"
                                )
                                payload["messages"] = retry_messages
                        response = await execute_with_retry(_do_post, max_retries=1)
                    else:
                        raise
        except httpx.HTTPStatusError as e:
            raise RuntimeError(
                f"OpenRouter API error (status {e.response.status_code}): {e.response.text}"
            ) from e

        data = response.json()
        usage = data.get("usage", {}) or {}
        choice = (data.get("choices") or [{}])[0]
        finish_reason = choice.get("finish_reason")
        logger.info(
            "OpenRouter usage model=%s finish=%s prompt=%s completion=%s total=%s remaining=%s",
            data.get("model", self.model),
            finish_reason,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            usage.get("total_tokens"),
            response.headers.get("x-ratelimit-remaining"),
        )
        try:
            message = data["choices"][0]["message"]
            raw_text = message.get("content") or ""
            if not raw_text.strip():
                raise RuntimeError(
                    f"OpenRouter model {data.get('model', self.model)} returned empty content "
                    f"(finish_reason={finish_reason}, usage={usage})."
                )
            return clean_json_response(raw_text)
        except (KeyError, IndexError, TypeError) as e:
            raise RuntimeError(
                f"Unexpected response structure from OpenRouter API: {data}"
            ) from e
