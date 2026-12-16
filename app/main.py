import asyncio
from contextlib import asynccontextmanager
import importlib.util
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.upload_limit import UploadBodyLimitMiddleware
from app.api.router import api_router
from app.db import session as db_session
from app.services.vector_db import VectorDBService

logger = logging.getLogger(__name__)


def _missing_api_key(value: str | None) -> bool:
    return not value or value.startswith(("your_", "replace_with_"))

def _validate_ai_config() -> None:
    """
    Fail fast at startup instead of mid-request when the configured LLM
    provider or embedding provider is missing required API credentials.
    """
    if settings.MOCK_AI:
        return
    provider = settings.LLM_PROVIDER.lower()
    embedding_provider = settings.EMBEDDING_PROVIDER.lower()
    errors = []
    if provider == "gemini" and _missing_api_key(settings.GEMINI_API_KEY):
        errors.append(
            "LLM_PROVIDER=gemini but GEMINI_API_KEY is not set: all AI features "
            "will fail at request time."
        )
    elif provider == "groq" and _missing_api_key(settings.GROQ_API_KEY):
        errors.append(
            "LLM_PROVIDER=groq but GROQ_API_KEY is not set: all AI features "
            "will fail at request time."
        )
    elif provider == "openrouter" and _missing_api_key(settings.OPENROUTER_API_KEY):
        errors.append(
            "LLM_PROVIDER=openrouter but OPENROUTER_API_KEY is not set: all AI features "
            "will fail at request time."
        )
    elif provider not in {"gemini", "groq", "openrouter"}:
        errors.append(f"Unsupported LLM_PROVIDER: {settings.LLM_PROVIDER}")

    if embedding_provider == "gemini" and _missing_api_key(settings.GEMINI_API_KEY):
        errors.append(
            "EMBEDDING_PROVIDER=gemini but GEMINI_API_KEY is not set: resume embeddings "
            "(upload + RAG chat) will fail at request time."
        )
    elif embedding_provider == "openrouter" and _missing_api_key(settings.OPENROUTER_API_KEY):
        errors.append(
            "EMBEDDING_PROVIDER=openrouter but OPENROUTER_API_KEY is not set: resume embeddings "
            "(upload + RAG chat) will fail at request time."
        )
    elif embedding_provider == "fastembed" and importlib.util.find_spec("fastembed") is None:
        errors.append(
            "EMBEDDING_PROVIDER=fastembed but the 'fastembed' package is not installed. "
            "Install requirements-oci.txt or set EMBEDDING_PROVIDER to 'openrouter' or 'gemini'."
        )
    elif embedding_provider not in {"gemini", "openrouter", "fastembed"}:
        errors.append(f"Unsupported EMBEDDING_PROVIDER: {settings.EMBEDDING_PROVIDER}")

    if errors:
        raise RuntimeError("Invalid AI configuration: " + " ".join(errors))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail-fast configuration checks and Qdrant collection init on startup
    _validate_ai_config()
    try:
        vector_db = VectorDBService()
        await vector_db.init_collection()
    except Exception as e:
        logger.error("Failed to initialize Qdrant collection on startup: %s", e)
    try:
        from app.services.embeddings import EmbeddingsService
        await EmbeddingsService().warm_up()
    except Exception as e:
        logger.warning("Failed to pre-warm embeddings service on startup: %s", e)
    yield
    # Close shared clients on shutdown to release pooled connections
    from app.core.http import close_http_client
    from app.services.vector_db import close_client as close_vector_client
    await close_http_client()
    await close_vector_client()


app = FastAPI(
    title=settings.APP_NAME,
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# Bound upload bodies before FastAPI's multipart parser runs.
app.add_middleware(
    UploadBodyLimitMiddleware,
    max_file_bytes=settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024,
)
# Enable CORS middleware for frontend communication. Added last so even early
# upload-limit responses receive the configured CORS headers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register central API router
app.include_router(api_router, prefix="/api")

@app.get("/")
async def root():
    return {
        "message": f"Welcome to the {settings.APP_NAME} API.",
        "status": "online"
    }


@app.get("/health", include_in_schema=False)
async def health():
    """Lightweight liveness endpoint used by the hosting platform."""
    return {"status": "ok"}


async def _check_database() -> None:
    """Execute a minimal query that wakes and verifies PostgreSQL."""
    async with db_session.engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def _check_qdrant() -> None:
    """Execute a read-only request that wakes and verifies Qdrant."""
    await VectorDBService().client.get_collections()


@app.get("/health/dependencies", include_in_schema=False)
async def dependency_health():
    """
    External uptime-monitor endpoint.

    It deliberately performs real, read-only requests against PostgreSQL and
    Qdrant so one HTTP check wakes the complete stateful backend. AI providers
    are not called because they do not sleep and probing them would consume
    quota unnecessarily.
    """
    names = ("postgres", "qdrant")
    results = await asyncio.gather(
        asyncio.wait_for(_check_database(), timeout=10),
        asyncio.wait_for(_check_qdrant(), timeout=10),
        return_exceptions=True,
    )
    dependencies = {
        name: "error" if isinstance(result, BaseException) else "ok"
        for name, result in zip(names, results)
    }

    if any(state == "error" for state in dependencies.values()):
        failed = [name for name, state in dependencies.items() if state == "error"]
        logger.warning("Dependency health check failed for: %s", ", ".join(failed))
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "dependencies": dependencies},
        )

    return {"status": "ok", "dependencies": dependencies}
