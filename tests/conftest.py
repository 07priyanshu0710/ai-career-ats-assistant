import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db import session
from app.models import Base, User, Resume  # noqa: F401 - registers tables on Base.metadata

# Override the database engine with an isolated in-memory SQLite database
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

_test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_test_session_maker = async_sessionmaker(
    bind=_test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

session.engine = _test_engine
session.async_session_maker = _test_session_maker


async def _init_test_db():
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


asyncio.run(_init_test_db())


@pytest.fixture(autouse=True)
def _isolate_test_settings(monkeypatch):
    """Keep test runs deterministic regardless of local .env provider choices."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "MOCK_AI", False)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "QDRANT_VECTOR_SIZE", 768)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", settings.GEMINI_API_KEY or "test-gemini-key")
    monkeypatch.setattr(settings, "GROQ_API_KEY", settings.GROQ_API_KEY or "test-groq-key")
    monkeypatch.setattr(settings, "AI_DAILY_GLOBAL_LIMIT", 0)
    monkeypatch.setattr(settings, "AI_DAILY_USER_LIMIT", 0)


@pytest.fixture(autouse=True)
def _reset_rate_limiters():
    """Reset in-memory rate-limit buckets and AI caches before every test.

    All tests share the same TestClient peer address ("testclient"), so
    per-IP counters and caches would otherwise leak across tests.
    """
    from app.api.endpoints.resumes import clear_endpoint_caches
    from app.core.rate_limit import clear_all_rate_limiters
    from app.services.embeddings import clear_embedding_cache
    from app.services.rag import clear_rag_cache
    from app.services.vector_db import clear_collection_cache

    def _clear_all():
        clear_all_rate_limiters()
        clear_endpoint_caches()
        clear_embedding_cache()
        clear_rag_cache()
        clear_collection_cache()

    _clear_all()
    yield
    _clear_all()
