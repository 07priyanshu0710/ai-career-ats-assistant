# AI Career & ATS Assistant

A portfolio-oriented candidate career intelligence platform powered by FastAPI, PostgreSQL, Qdrant, a bounded LangGraph workflow, and a Vite + React frontend.

**Verified baseline (2026-12-18):** 124 backend tests passing, Alembic at single head (`b2c3d4e5f6a7`), Python dependency check passing (`pip check`), Compose configs valid, and Vite frontend production build passing.

### Architecture intent

Qdrant, embeddings, provider portability, and LangGraph are intentional learning components. A short resume could be sent directly to an LLM, but this implementation demonstrates document/query embeddings, chunking, metadata-filtered retrieval, grounded generation, vector lifecycle management, structured-output validation, and bounded graph routing. These choices are presented as portfolio tradeoffs, not as requirements for every application at this scale.

---

## Key Features

- **Document Parsing & Hyperlink Extraction**: Extracts clean text streams and embedded hyperlinked URLs from PDF (`PyMuPDF`) and Word (`python-docx` with a 100 MB decompression zip-bomb guard) resumes.
- **Multi-Provider AI & Embeddings**: Supports **OpenRouter** (with `:free` model fallback routing and reasoning token caps), **Groq** (GPT-OSS native JSON Schema mode), **Gemini**, and an offline `MockProvider` (`MOCK_AI=true`). Embeddings run independently via **FastEmbed** (local CPU/ARM64 ONNX, 0 API calls), **OpenRouter** (batched API), or **Gemini**.
- **Centralized Prompt Engineering**: Managed prompt library (`app/core/ai/prompts.py`) enforcing prompt injection protection (`UNTRUSTED_DATA_WARNING`), strict schema bounds (`JSON_ONLY_RULE`), and zero-fabrication constraints (`NO_FABRICATION_RULE`).
- **Compensated Persistence & Vector Indexing**: PostgreSQL flush, Qdrant upsert, then SQL commit, with SQL rollback and best-effort vector cleanup on failure. Collection startup validates vector dimensions against `QDRANT_VECTOR_SIZE`.
- **Combined Upload + Persistent ATS Scoring**: Extracts structured profile data and optionally generates ATS feedback in one upload LLM call (`COMBINED_UPLOAD_ATS=true`), persisting `ats_feedback` in PostgreSQL to eliminate repeat LLM calls.
- **Single & Batch Career Workflows**: Supports single and batch job-description matching (`POST /resumes/{id}/match-jd` via LangGraph, `POST /resumes/{id}/match-jds` for up to 5 JDs in 1 call) and single/batch STAR bullet rewriting (`POST /resumes/{id}/optimize-bullet`, `POST /resumes/{id}/optimize-bullets` for up to 10 bullets in 1 call).
- **Grounded Career Advisor RAG Chat**: Context-grounded Q&A over candidate resumes using Qdrant cosine similarity filtered by `resume_id`, with bounded LRU caching and an optional short-resume direct-context fast path (`RAG_SKIP_EMBEDDINGS_BELOW_CHARS`).
- **Security & Quota Controls**: Candidate ownership enforcement, JWT authentication, account+IP failed-login lockout enforced before DB/`bcrypt` work, thread-offloaded password hashing, pre-parser upload size middleware, extracted-text/chunk ceilings, and optional UTC-day global/per-user AI budgets.

## Documentation

- [Architecture and API](docs/ARCHITECTURE.md)
- [AI engineering choices and evaluation](docs/AI_ENGINEERING.md)
- [Setup, verification, and operational notes](docs/RUNBOOK.md)

## Deployment Options

- **Always-Free Oracle Cloud VM (`$0/month`, recommended for always-on demo)**: Ubuntu 24.04 ARM64 (`VM.Standard.A1.Flex`) running `docker-compose.prod.yml` (PostgreSQL, Qdrant, FastAPI + local FastEmbed, and Caddy with automatic HTTPS).
- **Split Free Cloud Demo**: Vercel (`frontend/`), Render (`render.yaml`), Neon PostgreSQL (`DATABASE_URL`), and Qdrant Cloud (`QDRANT_URL` + `QDRANT_API_KEY`).

Follow the [deployment walkthrough](docs/RUNBOOK.md) for setup details. Both setups are intended for synthetic portfolio data, not production candidate PII.

---

## System Architecture & GenAI Pipeline

```mermaid
flowchart TD
    subgraph Client["Client Application"]
        SPA["Vite + React 18 SPA Dashboard"]
    end

    subgraph API["FastAPI Backend Engine (Async REST APIs)"]
        AUTH["Authentication Service (JWT & Lockout)"]
        PARSER_EP["Resume Processing API (PDF / DOCX)"]
        ATS_EP["ATS & Bullet Optimizer Endpoints"]
        RAG_EP["RAG Q&A Endpoint"]
        MATCH_EP["Single & Batch JD Match Endpoints"]
    end

    subgraph Orchestrator["LangGraph Evaluation Workflow"]
        PREP["Evidence Preparation"]
        EVAL["Structured Evaluation"]
        VAL["Output Validation"]
        PREP --> EVAL --> VAL
        VAL -->|Malformed, one retry| EVAL
    end

    subgraph RAG["RAG Retrieval Pipeline"]
        INGEST["Document Ingestion & Chunker"]
        EMBED["Embeddings (FastEmbed / OpenRouter / Gemini)"]
        RETRIEVE["Semantic Context Search (Cosine Similarity)"]
        AUGMENT["Context Augmentation & Prompt Building"]
        INGEST --> EMBED --> RETRIEVE --> AUGMENT
    end

    subgraph Storage["Data Stores"]
        PG[(PostgreSQL 16 DB\nUsers, Resumes & ATS Feedback)]
        QDRANT[(Qdrant Vector DB\nChunk Vector Embeddings)]
    end

    subgraph Models["LLM Provider Layer"]
        LLM["OpenRouter / Groq / Gemini / Mock"]
    end

    SPA -->|HTTP / REST| API
    API --> AUTH
    API --> PARSER_EP
    API --> ATS_EP
    API --> RAG_EP
    API --> MATCH_EP

    PARSER_EP --> PG
    PARSER_EP --> INGEST
    EMBED --> QDRANT
    RAG_EP --> RETRIEVE
    RETRIEVE --> QDRANT
    MATCH_EP --> Orchestrator
    Orchestrator --> LLM
    ATS_EP --> LLM
    AUGMENT --> LLM
    LLM -->|Structured JSON / Text| SPA
```

---

## Project Structure

```
├── app/
│   ├── main.py                  # FastAPI app entrypoint, startup checks, health endpoints
│   ├── agents/
│   │   ├── state.py             # LangGraph state schema definition
│   │   └── workflow.py          # Evidence, evaluation, and validation graph
│   ├── api/
│   │   ├── deps.py              # Auth dependency injection (JWT candidate verification)
│   │   ├── router.py            # Central API router (/api/v1)
│   │   └── endpoints/
│   │       ├── auth.py          # Registration, JWT token login & brute-force lockout
│   │       └── resumes.py       # Resume CRUD, upload, ATS, bullet optimizer, JD match & RAG chat
│   ├── core/
│   │   ├── cache.py             # Shared bounded LRUCache helper
│   │   ├── config.py            # Validated Pydantic environment configuration
│   │   ├── http.py              # Shared httpx.AsyncClient pool & backoff retries
│   │   ├── rate_limit.py        # Sliding-window rate limiters & daily AI quota limiter
│   │   ├── security.py          # Password hashing (bcrypt) & JWT creation/decoding
│   │   ├── upload_limit.py      # Pre-multipart ASGI request-body limiter
│   │   └── ai/
│   │       ├── base.py          # Abstract LLMProvider interface
│   │       ├── factory.py       # LLM provider factory (openrouter, groq, gemini, mock)
│   │       ├── prompts.py       # Centralized prompt templates & OpenAPI-subset schemas
│   │       ├── utils.py         # JSON extraction, schema helpers & concurrency gates
│   │       └── providers/       # OpenRouter, Groq, Gemini, and Mock providers
│   ├── db/                      # SQLAlchemy async session & base model setup
│   ├── models/                  # User and Resume SQLAlchemy models
│   ├── schemas/                 # Pydantic request/response schemas
│   └── services/
│       ├── ats.py               # ATS feedback generator & cache
│       ├── chunker.py           # Paragraph & character-bounded text chunker
│       ├── embeddings.py        # FastEmbed, OpenRouter & Gemini embeddings service
│       ├── rag.py               # Retrieval-Augmented Generation service
│       ├── resume_ops.py        # Upload parsing/fallback & batch alignment helpers
│       ├── vector_db.py         # Shared AsyncQdrantClient service layer
│       └── parsers/             # PDF and DOCX document parser implementations
├── alembic/                     # Database migrations (head: b2c3d4e5f6a7)
├── deploy/                      # Caddyfile, proxy.Dockerfile, oci-setup.sh, backup.sh
├── frontend/                    # Vite + React 18 SPA Dashboard
├── .github/workflows/ci.yml     # GitHub Actions CI (backend tests + frontend build)
├── docs/                        # Architecture, AI engineering, and runbook documentation
└── tests/                       # Pytest unit, integration, and opt-in eval tests
```

---

## Local Setup & Quickstart

### Prerequisites

- Python 3.12+
- Node.js 20.19+ (or 22.12+)
- Docker & Docker Compose (for PostgreSQL and Qdrant)

### 1. Database & Vector Services
Start PostgreSQL (port `5435`) and Qdrant (port `6333`):
```bash
# Create local configuration, then replace every placeholder secret/API key.
cp .env.example .env

docker compose up -d db qdrant
```

### 2. Backend Setup
```bash
# Activate virtual environment
source .venv/bin/activate

# Install runtime dependencies
# Use requirements-oci.txt if keeping EMBEDDING_PROVIDER=fastembed from .env.example
pip install -r requirements-oci.txt

# Install test dependencies
pip install -r requirements-dev.txt

# Run database migrations
alembic upgrade head

# Start FastAPI dev server (port 8000)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
- **API Base URL**: `http://localhost:8000`
- **Swagger Documentation**: `http://localhost:8000/docs`

### 3. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
- **React App**: `http://localhost:5173`

---

## Running Automated Tests

Run the complete backend unit and integration test suite:
```bash
.venv/bin/python3 -m pytest -q
```
All unit and integration tests across agents, API endpoints, audit regressions, batching, cloud configuration, parsers, RAG, resume CRUD, security, and prompt templates execute cleanly.

For dependency, migration, frontend, and runtime checks, follow the [setup and verification runbook](docs/RUNBOOK.md). The implemented request flows, limits, and failure behavior are summarized in [Architecture](docs/ARCHITECTURE.md).

## Operational Boundaries

- The supported product is candidate self-service; there are no recruiter or job-management APIs.
- `LLM_PROVIDER` (`openrouter`, `groq`, `gemini`) and `EMBEDDING_PROVIDER` (`fastembed`, `openrouter`, `gemini`) are configured independently. `QDRANT_VECTOR_SIZE` auto-defaults to `384` when `EMBEDDING_PROVIDER=fastembed` (unless explicitly set) and `768` for Gemini.
- PDF and DOCX are the only accepted upload formats (validated by extension, magic-byte header, and 100 MB DOCX zip-bomb guard). OCR, antivirus scanning, and encrypted-document processing are not implemented.
- Uploaded file bytes are processed in memory and not retained. PostgreSQL stores extracted text, structured profile data, ATS feedback, JD evaluation history, and application tracker records; Qdrant stores chunk text and dense/sparse vectors.
- Per-minute rate limits, daily AI quotas, and in-memory LRU caches are per process.
- Qdrant startup initialization is best effort. Write paths retry collection creation and validate vector dimensions; ATS, JD, bullet optimization, and RAG retrieval failures return `503` rather than invented scores.
- PostgreSQL and Qdrant writes are ordered and compensated, not globally atomic. See the [runbook](docs/RUNBOOK.md) for operational boundaries.
