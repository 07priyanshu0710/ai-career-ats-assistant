from typing import Any, Dict
import httpx
from app.core.ai.base import LLMProvider
from app.core.ai.utils import clean_json_response
from app.core.config import settings

class GeminiProvider(LLMProvider):
    """
    Concrete implementation of LLMProvider for the Google Gemini Developer API.
    """

    def __init__(self, api_key: str = None, model: str = None):
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model = model or settings.GEMINI_MODEL
        self.base_url = "https://generativelanguage.googleapis.com/v1beta"

    def _prepare_payload(
        self,
        prompt: str,
        system_prompt: str = None,
        temperature: float = 0.0,
        response_schema: Any = None,
        **kwargs: Any
    ) -> Dict[str, Any]:
        """
        Builds the API payload including generationConfig and responseSchema if specified.
        """
        contents = [
            {
                "role": "user",
                "parts": [{"text": prompt}]
            }
        ]

        generation_config: Dict[str, Any] = {
            "temperature": temperature,
            **kwargs
        }

        if response_schema is not None:
            if not isinstance(response_schema, dict):
                raise ValueError(
                    "response_schema must be a plain dict matching Gemini's "
                    "responseSchema subset (no Pydantic classes, $defs, anyOf, "
                    "or type arrays). See app/core/ai/prompts.py."
                )
            generation_config["responseMimeType"] = "application/json"
            generation_config["responseSchema"] = response_schema

        payload = {
            "contents": contents,
            "generationConfig": generation_config
        }

        if system_prompt:
            payload["systemInstruction"] = {
                "parts": [{"text": system_prompt}]
            }

        return payload

    async def generate(
        self,
        prompt: str,
        system_prompt: str = None,
        temperature: float = 0.0,
        response_schema: Any = None,
        **kwargs: Any
    ) -> str:
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set. Please provide it in your configuration.")

        url = f"{self.base_url}/models/{self.model}:generateContent"
        headers = {"x-goog-api-key": self.api_key}
        payload = self._prepare_payload(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=temperature,
            response_schema=response_schema,
            **kwargs
        )

        async def _do_post(client: httpx.AsyncClient):
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            return response

        from app.core.http import execute_with_retry
        try:
            response = await execute_with_retry(_do_post)
        except httpx.HTTPStatusError as e:
            raise RuntimeError(f"Gemini API error (status {e.response.status_code}): {e.response.text}") from e

        data = response.json()
        try:
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            return clean_json_response(raw_text)
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"Unexpected response structure from Gemini API: {data}") from e
