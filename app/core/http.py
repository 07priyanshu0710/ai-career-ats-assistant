import asyncio
import logging
import random
from typing import Callable, Any
import httpx

logger = logging.getLogger(__name__)

_shared_client: httpx.AsyncClient | None = None
_client_lock = asyncio.Lock()

async def get_http_client(timeout: float = 120.0) -> httpx.AsyncClient:
    """
    Returns a shared, long-lived httpx.AsyncClient instance with connection pooling.
    Prevents TLS handshake overhead and socket churn on per-request calls.

    Creation is serialized with a lock so concurrent first requests cannot
    race to construct (and leak) multiple clients.
    """
    global _shared_client
    async with _client_lock:
        if _shared_client is None or _shared_client.is_closed:
            limits = httpx.Limits(max_keepalive_connections=20, max_connections=100)
            _shared_client = httpx.AsyncClient(timeout=timeout, limits=limits)
        return _shared_client

async def close_http_client() -> None:
    """Closes the shared HTTP client session if open."""
    global _shared_client
    if _shared_client is not None and not _shared_client.is_closed:
        await _shared_client.aclose()
        _shared_client = None

def _is_daily_quota_exhausted(response: httpx.Response | None) -> bool:
    """Detect daily-quota 429 responses so callers fail fast instead of burning retries."""
    if response is None:
        return False
    remaining = response.headers.get("x-ratelimit-remaining")
    if remaining is not None:
        try:
            if int(remaining) <= 0:
                return True
        except ValueError:
            pass
    body_lower = (response.text or "").lower()
    return "per-day" in body_lower or "free-models-per-day" in body_lower or "daily limit" in body_lower


async def execute_with_retry(
    async_fn: Callable[[httpx.AsyncClient], Any],
    max_retries: int = 3,
    initial_delay: float = 1.0,
    timeout: float = 120.0
) -> Any:
    """
    Executes an async HTTP request function using the shared client,
    retrying automatically with exponential backoff on HTTP 429/503 status codes.
    """
    client = await get_http_client(timeout=timeout)
    delay = initial_delay

    for attempt in range(max_retries + 1):
        try:
            return await async_fn(client)
        except httpx.HTTPStatusError as e:
            status_code = e.response.status_code if e.response is not None else 0
            if status_code in (429, 503) and attempt < max_retries:
                retry_delay = delay
                if status_code == 429 and e.response is not None:
                    if _is_daily_quota_exhausted(e.response):
                        raise e
                    retry_after = e.response.headers.get("retry-after")
                    if retry_after:
                        try:
                            server_delay = max(0.0, float(retry_after))
                        except ValueError:
                            server_delay = 0.0
                        # A daily-quota response can ask the caller to wait for
                        # hours. Do not pin an API worker that long; fail fast
                        # and let the user retry after the quota reset instead.
                        if server_delay > 60.0:
                            raise e
                        retry_delay = max(retry_delay, server_delay)
                logger.warning(
                    "Cloud API rate limit or service unavailable (status %d). Retrying attempt %d/%d in %.1f seconds...",
                    status_code, attempt + 1, max_retries, retry_delay
                )
                await asyncio.sleep(retry_delay)
                # Exponential backoff with jitter to avoid synchronized retries
                delay = retry_delay * 2 + random.uniform(0, 1)
            else:
                raise e
        except (httpx.TimeoutException, httpx.ConnectError) as e:
            if attempt < max_retries:
                logger.warning(
                    "Network error (%s). Retrying attempt %d/%d in %.1f seconds...",
                    type(e).__name__, attempt + 1, max_retries, delay
                )
                await asyncio.sleep(delay)
                delay = delay * 2 + random.uniform(0, 1)
            else:
                raise e
