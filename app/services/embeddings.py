import asyncio
import hashlib
import threading
from typing import Any, Dict, List

import anyio
import httpx

from app.core.cache import LRUCache
from app.core.config import settings
from app.core.http import execute_with_retry

_OPENROUTER_EMBEDDINGS_URL = "https://openrouter.ai/api/v1/embeddings"
_OPENROUTER_BATCH_SIZE = 50

_fastembed_model: Any = None
_fastembed_model_name: str | None = None
_fastembed_lock = threading.Lock()

# Bounded LRU cache for RETRIEVAL_QUERY embeddings so repeated questions
# do not spend extra embedding API calls.
_query_cache: LRUCache[List[float]] = LRUCache(256)


def clear_embedding_cache() -> None:
    _query_cache.clear()


def _get_fastembed_model():
    """Lazily initialize and reuse a process-wide FastEmbed ONNX model."""
    global _fastembed_model, _fastembed_model_name
    model_name = settings.FASTEMBED_MODEL
    with _fastembed_lock:
        if _fastembed_model is None or _fastembed_model_name != model_name:
            try:
                from fastembed import TextEmbedding
            except ImportError as exc:
                raise RuntimeError(
                    "EMBEDDING_PROVIDER=fastembed requires the 'fastembed' package. "
                    "Install it with `pip install fastembed`."
                ) from exc
            kwargs: Dict[str, Any] = {"model_name": model_name}
            if settings.FASTEMBED_CACHE_DIR:
                kwargs["cache_dir"] = settings.FASTEMBED_CACHE_DIR
            _fastembed_model = TextEmbedding(**kwargs)
            _fastembed_model_name = model_name
        return _fastembed_model


class EmbeddingsService:
    """
    Generates vector embeddings using the configured provider:
    - 'gemini': Google Gemini Developer REST API
    - 'openrouter': OpenRouter OpenAI-compatible Embeddings API (batched array input)
    - 'fastembed': Local CPU/ARM64 ONNX embeddings via FastEmbed (0 external API calls)
    """

    def __init__(self):
        self.provider = settings.EMBEDDING_PROVIDER.lower()
        self.api_key = settings.GEMINI_API_KEY
        self.model = settings.GEMINI_EMBEDDING_MODEL
        self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:embedContent"

        if not settings.MOCK_AI:
            if self.provider == "gemini" and not settings.GEMINI_API_KEY:
                raise ValueError(
                    "GEMINI_API_KEY is not set but embeddings require the Gemini API. "
                    "Set GEMINI_API_KEY in your environment or enable MOCK_AI."
                )
            if self.provider == "openrouter" and not settings.OPENROUTER_API_KEY:
                raise ValueError(
                    "OPENROUTER_API_KEY is not set but EMBEDDING_PROVIDER=openrouter. "
                    "Set OPENROUTER_API_KEY in your environment or enable MOCK_AI."
                )

    async def warm_up(self) -> None:
        """Pre-load the local FastEmbed ONNX model on startup so first upload/chat is fast."""
        if settings.MOCK_AI or self.provider != "fastembed":
            return
        await anyio.to_thread.run_sync(_get_fastembed_model)

    def _openrouter_headers(self) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        if settings.OPENROUTER_SITE_URL:
            headers["HTTP-Referer"] = settings.OPENROUTER_SITE_URL
        if settings.OPENROUTER_APP_NAME:
            headers["X-Title"] = settings.OPENROUTER_APP_NAME
        return headers

    def _openrouter_payload(self, input_data: str | List[str]) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": settings.OPENROUTER_EMBEDDING_MODEL,
            "input": input_data,
            "encoding_format": "float",
        }
        if settings.OPENROUTER_EMBEDDING_DIMENSIONS is not None:
            payload["dimensions"] = settings.OPENROUTER_EMBEDDING_DIMENSIONS
        return payload

    async def _embed_gemini(self, text: str, task_type: str) -> List[float]:
        payload = {
            "content": {"parts": [{"text": text}]},
            "task_type": task_type,
            "outputDimensionality": settings.QDRANT_VECTOR_SIZE,
        }
        headers = {"x-goog-api-key": self.api_key}

        async def _do_post(client: httpx.AsyncClient):
            response = await client.post(self.url, headers=headers, json=payload, timeout=30.0)
            response.raise_for_status()
            return response

        try:
            response = await execute_with_retry(_do_post)
            data = response.json()
            if "embedding" not in data or "values" not in data["embedding"]:
                raise Exception(f"Unexpected embeddings payload format: {data}")
            return data["embedding"]["values"]
        except Exception as e:
            raise Exception(f"Gemini Embeddings API error: {str(e)}") from e

    async def _embed_openrouter_batch(self, texts: List[str]) -> List[List[float]]:
        headers = self._openrouter_headers()
        payload = self._openrouter_payload(texts if len(texts) > 1 else texts[0])

        async def _do_post(client: httpx.AsyncClient):
            response = await client.post(
                _OPENROUTER_EMBEDDINGS_URL,
                headers=headers,
                json=payload,
                timeout=45.0,
            )
            response.raise_for_status()
            return response

        try:
            response = await execute_with_retry(_do_post, max_retries=1)
            data = response.json()
            items = data.get("data")
            if not isinstance(items, list) or len(items) != len(texts):
                raise Exception(f"Unexpected OpenRouter embeddings payload format: {data}")
            sorted_items = sorted(items, key=lambda item: item.get("index", 0))
            return [list(item["embedding"]) for item in sorted_items]
        except Exception as e:
            raise Exception(f"OpenRouter Embeddings API error: {str(e)}") from e

    async def _embed_fastembed_batch(self, texts: List[str], task_type: str) -> List[List[float]]:
        def _run_sync() -> List[List[float]]:
            model = _get_fastembed_model()
            if task_type == "RETRIEVAL_QUERY" and hasattr(model, "query_embed"):
                vectors = model.query_embed(texts)
            else:
                vectors = model.embed(texts)
            return [vec.tolist() if hasattr(vec, "tolist") else list(vec) for vec in vectors]

        return await anyio.to_thread.run_sync(_run_sync)

    async def generate_embedding(self, text: str, task_type: str = "RETRIEVAL_DOCUMENT") -> List[float]:
        """Generate a single embedding vector for the input text."""
        if not text or not text.strip():
            return []

        if settings.MOCK_AI:
            return [0.1] * settings.QDRANT_VECTOR_SIZE

        cache_key = None
        if task_type == "RETRIEVAL_QUERY":
            raw_key = f"{self.provider}:{self.model}:{settings.OPENROUTER_EMBEDDING_MODEL}:{settings.FASTEMBED_MODEL}:{settings.QDRANT_VECTOR_SIZE}:{text.strip()}"
            cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
            cached = _query_cache.get(cache_key)
            if cached is not None:
                return list(cached)

        if self.provider == "openrouter":
            vectors = await self._embed_openrouter_batch([text])
            vector = vectors[0]
        elif self.provider == "fastembed":
            vectors = await self._embed_fastembed_batch([text], task_type=task_type)
            vector = vectors[0]
        else:
            vector = await self._embed_gemini(text, task_type=task_type)

        if cache_key is not None and vector:
            _query_cache.put(cache_key, list(vector))
        return vector

    async def generate_embeddings_batch(
        self,
        texts: List[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
        max_concurrency: int = 5,
    ) -> List[List[float]]:
        """
        Generate embedding vectors for a list of strings.

        - 'openrouter': packs up to 50 chunks per HTTP request to minimize API calls.
        - 'fastembed': embeds all chunks locally in a single thread-pool batch (0 API calls).
        - 'gemini': runs bounded concurrent calls through `generate_embedding`.
        """
        if not texts:
            return []
        if len(texts) > settings.MAX_EMBEDDING_CHUNKS:
            raise ValueError(
                f"Embedding batch exceeds the configured {settings.MAX_EMBEDDING_CHUNKS}-chunk limit"
            )
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")

        if settings.MOCK_AI:
            return [[0.1] * settings.QDRANT_VECTOR_SIZE for _ in texts]

        if self.provider == "fastembed":
            return await self._embed_fastembed_batch(texts, task_type=task_type)

        if self.provider == "openrouter":
            all_vectors: List[List[float]] = []
            for start in range(0, len(texts), _OPENROUTER_BATCH_SIZE):
                batch = texts[start : start + _OPENROUTER_BATCH_SIZE]
                all_vectors.extend(await self._embed_openrouter_batch(batch))
            return all_vectors

        results: List[List[float] | None] = [None] * len(texts)

        async def _worker(worker_index: int) -> None:
            for index in range(worker_index, len(texts), max_concurrency):
                results[index] = await self.generate_embedding(
                    texts[index],
                    task_type=task_type,
                )

        worker_count = min(max_concurrency, len(texts))
        async with asyncio.TaskGroup() as task_group:
            for worker_index in range(worker_count):
                task_group.create_task(_worker(worker_index))

        return [result for result in results if result is not None]
