import ssl
from typing import Any, List, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

class Settings(BaseSettings):
    # App General Settings
    APP_NAME: str = "AI Career & ATS Assistant"
    # Use an application-specific alias so unrelated host-level DEBUG values
    # cannot make settings validation fail during import.
    DEBUG: bool = Field(default=False, validation_alias="HIRING_DEBUG")

    # LLM Choice Settings
    LLM_PROVIDER: Literal["groq", "gemini", "openrouter"] = Field(
        default="groq",
        description="Active text-generation provider: 'groq', 'gemini', or 'openrouter'",
    )
    EMBEDDING_PROVIDER: Literal["gemini", "openrouter", "fastembed"] = Field(
        default="gemini",
        description="Active embedding provider: 'gemini', 'openrouter', or 'fastembed'",
    )
    MOCK_AI: bool = Field(default=False, description="Enable mock AI responses to bypass rate limits")

    # Gemini Settings
    GEMINI_API_KEY: str | None = Field(default=None, description="Google Gemini API key")
    GEMINI_MODEL: str = Field(default="gemini-3.5-flash", description="Gemini model name")
    GEMINI_EMBEDDING_MODEL: str = Field(
        default="gemini-embedding-001",
        description="Gemini model used for text embeddings"
    )

    # OpenRouter Settings
    OPENROUTER_API_KEY: str | None = Field(default=None, description="OpenRouter API key")
    OPENROUTER_MODEL: str = Field(
        default="nvidia/nemotron-3.5-super-vl:free",
        description="Primary OpenRouter model slug for structured JSON tasks (use ':free' models for $0 tier)",
    )
    OPENROUTER_CHAT_MODEL: str | None = Field(
        default="nvidia/nemotron-3.5-lightning:free",
        description="Optional faster OpenRouter model slug used for unstructured RAG chat",
    )
    OPENROUTER_FALLBACK_MODELS: List[str] = Field(
        default_factory=lambda: [
            "z-ai/glm-5.3:free",
            "openrouter/free",
        ],
        description="Ordered OpenRouter fallback model slugs passed in a single API call (max 3 total including primary)",
    )
    OPENROUTER_MAX_TOKENS: int = Field(
        default=8192,
        ge=1,
        le=65_536,
        description="Maximum OpenRouter completion tokens per request (leaves headroom for reasoning + JSON)",
    )
    OPENROUTER_REASONING_MAX_TOKENS: int = Field(
        default=512,
        ge=64,
        le=8192,
        description="Hard cap on OpenRouter internal reasoning tokens so reasoning never exhausts max_tokens",
    )
    OPENROUTER_MAX_CONCURRENCY: int = Field(
        default=1,
        ge=1,
        le=30,
        description="Maximum simultaneous OpenRouter requests per application process",
    )
    OPENROUTER_STRICT_JSON_SCHEMA: bool = Field(
        default=False,
        description="Use native json_schema strict mode on OpenRouter; False uses json_object + schema prompt for broader :free model compatibility",
    )
    OPENROUTER_EMBEDDING_MODEL: str = Field(
        default="nvidia/nemotron-3.5-embed-1b:free",
        description="OpenRouter embedding model slug",
    )
    OPENROUTER_EMBEDDING_DIMENSIONS: int | None = Field(
        default=None,
        ge=64,
        le=4096,
        description="Optional embedding output dimensions (only for models that support adjustable dimensions)",
    )
    OPENROUTER_SITE_URL: str | None = Field(
        default=None,
        description="Optional HTTP-Referer attribution header for OpenRouter",
    )
    OPENROUTER_APP_NAME: str = Field(
        default="AI Career & ATS Assistant",
        description="Optional X-Title attribution header for OpenRouter",
    )

    # Local FastEmbed Settings (0 API calls, runs on CPU/ARM64)
    FASTEMBED_MODEL: str = Field(
        default="BAAI/bge-small-en-v1.5",
        description="Local FastEmbed model name when EMBEDDING_PROVIDER=fastembed",
    )
    FASTEMBED_CACHE_DIR: str | None = Field(
        default=None,
        description="Optional persistent directory for FastEmbed ONNX model weights",
    )

    # Groq Settings
    GROQ_API_KEY: str | None = Field(default=None, description="Groq API key")
    GROQ_MODEL: str = Field(default="openai/gpt-oss-20b", description="Groq model name")
    GROQ_REASONING_EFFORT: Literal["low", "medium", "high"] = Field(
        default="low",
        description="GPT-OSS reasoning effort; low conserves free-tier tokens",
    )
    GROQ_MAX_COMPLETION_TOKENS: int = Field(
        default=4096,
        ge=1,
        le=65_536,
        description="Maximum Groq completion tokens per request",
    )
    GROQ_MAX_CONCURRENCY: int = Field(
        default=1,
        ge=1,
        le=30,
        description="Maximum simultaneous Groq requests per application process",
    )

    # Database Settings
    DATABASE_URL: str | None = Field(
        default=None,
        description="Complete PostgreSQL URL, such as Neon's pooled connection string",
    )
    POSTGRES_USER: str = Field(default="postgres")
    POSTGRES_PASSWORD: str | None = Field(
        default=None,
        description="Required for local component-based PostgreSQL configuration",
    )
    POSTGRES_DB: str = Field(default="hiring_assistant")
    POSTGRES_HOST: str = Field(default="localhost")
    POSTGRES_PORT: int = Field(default=5435)

    # Qdrant Settings
    QDRANT_URL: str | None = Field(default=None, description="Qdrant Cloud cluster URL")
    QDRANT_API_KEY: str | None = Field(default=None, description="Qdrant Cloud database API key")
    QDRANT_PATH: str | None = Field(
        default=None,
        description="Optional local filesystem path for embedded Qdrant (single-process local dev without Docker)",
    )
    QDRANT_HOST: str = Field(default="localhost")
    QDRANT_PORT: int = Field(default=6333)
    QDRANT_VECTOR_SIZE: int = Field(
        default=768,
        ge=64,
        le=4096,
        description="Vector dimension for the Qdrant resumes collection (e.g., 768 for Gemini, 384 for bge-small-en-v1.5)",
    )

    # AI Cost & Quota Optimization Settings
    EMBEDDING_CHUNK_SIZE: int = Field(
        default=1000,
        ge=200,
        le=4000,
        description="Target character size per chunk (larger chunks reduce vector count and API calls)",
    )
    EMBEDDING_CHUNK_OVERLAP: int = Field(
        default=100,
        ge=0,
        le=1000,
        description="Character overlap between adjacent text chunks",
    )
    COMBINED_UPLOAD_ATS: bool = Field(
        default=True,
        description="Extract profile and generate ATS feedback in one LLM call during upload",
    )
    RAG_SKIP_EMBEDDINGS_BELOW_CHARS: int = Field(
        default=6000,
        ge=0,
        le=50_000,
        description="If > 0, resumes shorter than this character count skip embedding retrieval in chat to save API calls",
    )
    AI_DAILY_GLOBAL_LIMIT: int = Field(
        default=0,
        ge=0,
        description="Global per-UTC-day AI call cap per process (0 disables; set e.g. 45 for OpenRouter free tier)",
    )
    AI_DAILY_USER_LIMIT: int = Field(
        default=0,
        ge=0,
        description="Per-user per-UTC-day AI call cap per process (0 disables; set e.g. 15 to prevent one user exhausting quota)",
    )

    # Upload Settings
    MAX_UPLOAD_SIZE_MB: int = Field(default=10, gt=0, description="Maximum allowed resume upload size in megabytes")
    MAX_EXTRACTED_TEXT_CHARS: int = Field(
        default=200_000,
        gt=0,
        description="Maximum extracted resume text retained and indexed",
    )
    MAX_EMBEDDING_CHUNKS: int = Field(
        default=500,
        gt=0,
        description="Maximum vector chunks generated for one resume",
    )

    # CORS Settings
    CORS_ORIGINS: List[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"],
        description="Allowed browser origins for CORS (e.g. the frontend dev server)"
    )

    # Security Settings
    SECRET_KEY: str = Field(..., description="JWT secret signing key (required - set via SECRET_KEY env var or .env)")
    ALGORITHM: str = Field(default="HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60)


    @field_validator("SECRET_KEY")
    @classmethod
    def _validate_secret_key(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters long")
        if v.startswith("replace_with_"):
            raise ValueError("SECRET_KEY must be replaced with a random secret")
        return v

    @field_validator("POSTGRES_PASSWORD")
    @classmethod
    def _validate_database_password(cls, v: str | None) -> str | None:
        if v is not None and len(v) < 12:
            raise ValueError("POSTGRES_PASSWORD must be at least 12 characters long")
        return v

    @model_validator(mode="after")
    def _validate_service_connections(self):
        if "QDRANT_VECTOR_SIZE" not in self.model_fields_set and self.EMBEDDING_PROVIDER == "fastembed":
            self.QDRANT_VECTOR_SIZE = 384
        if not self.DATABASE_URL and not self.POSTGRES_PASSWORD:
            raise ValueError("Set DATABASE_URL or POSTGRES_PASSWORD")
        if self.QDRANT_URL and not self.QDRANT_API_KEY:
            raise ValueError("QDRANT_API_KEY is required when QDRANT_URL is set")
        return self

    @property
    def database_url(self) -> str:
        if self.DATABASE_URL:
            url = make_url(self.DATABASE_URL.strip())
            if url.get_backend_name() not in ("postgresql", "postgres"):
                raise ValueError("DATABASE_URL must be a PostgreSQL URL")
            # Neon supplies libpq-specific TLS query arguments. asyncpg receives
            # a verified SSLContext via database_connect_args instead.
            url = url.set(drivername="postgresql+asyncpg").difference_update_query(
                ["sslmode", "channel_binding"]
            )
            return url.render_as_string(hide_password=False)

        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        ).render_as_string(hide_password=False)

    @property
    def database_connect_args(self) -> dict[str, Any]:
        if not self.DATABASE_URL:
            return {}
        url = make_url(self.DATABASE_URL.strip())
        ssl_mode = str(url.query.get("sslmode", "")).lower()
        if ssl_mode in {"require", "verify-ca", "verify-full"} or (
            url.host and url.host.endswith(".neon.tech")
        ):
            return {"ssl": ssl.create_default_context()}
        return {}

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

settings = Settings()
