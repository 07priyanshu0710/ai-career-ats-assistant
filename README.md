# AI Career & ATS Assistant

A portfolio-oriented AI engineering project powered by FastAPI, PostgreSQL, Qdrant, a bounded LangGraph workflow, and a Vite + React frontend.

**Verified baseline (2026-09-03):** 94 backend tests passing, frontend production build passing, Python dependency check passing, and zero npm audit findings.

### Architecture intent

Qdrant, embeddings, provider portability, and LangGraph are intentional learning components. A short resume could be sent directly to an LLM, but this implementation demonstrates document/query embeddings, chunking, metadata-filtered retrieval, grounded generation, vector lifecycle management, structured-output validation, and bounded graph routing. These choices are presented as portfolio tradeoffs, not as requirements for every application at this scale.

---

## Key Features

- **Document Parsing & Hyperlink Extraction**: Extracts clean text streams and embedded hyperlinked URLs from PDF (`PyMuPDF`) and Word (`python-docx`) resumes.
- **Centralized Prompt Engineering**: Managed prompt library (`app/core/ai/prompts.py`) enforcing prompt injection protection (`UNTRUSTED_DATA_WARNING`), strict schema bounds (`JSON_ONLY_RULE`), and zero-fabrication constraints (`NO_FABRICATION_RULE`).
- **Compensated Persistence & Vector Indexing**: PostgreSQL flush, Qdrant upsert, then SQL commit, with SQL rollback and best-effort vector cleanup on failure. This minimizes inconsistent cross-store state without claiming a distributed transaction.
- **ATS Optimization Scoring**: Calculates ATS readability, formatting feedback, skill keyword density, and actionable suggestions with MD5 hashing cache to prevent redundant LLM invocations.
- **Grounded Career Advisor RAG Chat**: Context-grounded Q&A over candidate resumes using Qdrant vector search and cosine similarity.
- **LangGraph JD Matcher**: Bounded workflow that prepares resume evidence, generates a structured job match, validates the result, and retries malformed model output once.
- **Multi-Resume Management**: Candidate CRUD lifecycle (`GET /resumes`, `GET /resumes/{id}`, `DELETE /resumes/{id}`) allowing users to manage, inspect, or delete uploaded resumes.
- **Security & Resource Controls**: Candidate ownership enforcement, JWT authentication, account-scoped failed-login limits, pre-parser upload bounding, extracted-text/chunk ceilings, and shared HTTP/Qdrant clients.

## Documentation

- [Architecture and API](docs/ARCHITECTURE.md)
- [AI engineering choices and evaluation](docs/AI_ENGINEERING.md)
- [Setup, verification, and operational notes](docs/RUNBOOK.md)
- [Private learning curriculum](curriculum/README.md)

## Free Portfolio Deployment

The repository supports a split free-tier demo deployment:

- Vercel: static Vite frontend (`frontend/` as the project root)
- Render: FastAPI backend using `render.yaml`
- Neon: pooled PostgreSQL connection through `DATABASE_URL`
- Qdrant Cloud: HTTPS cluster through `QDRANT_URL` and `QDRANT_API_KEY`

Follow the [cloud deployment walkthrough](docs/RUNBOOK.md#free-cloud-demo-deployment).
This setup is appropriate for synthetic portfolio data, not production candidate
information.

---

## System Architecture & GenAI Pipeline

```mermaid
flowchart TD
    subgraph Client["Client Application"]
        SPA["Vite + React 18 SPA Dashboard"]
    end

    subgraph API["FastAPI Backend Engine (Async REST APIs)"]
        AUTH["Authentication Service (JWT & Rate Limiter)"]
        PARSER_EP["Resume Processing API (PDF / DOCX)"]
        RAG_EP["RAG Q&A Endpoint"]
        MATCH_EP["Job Match Endpoint"]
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
        EMBED["Embeddings Generator (Gemini, 768 dimensions)"]
        RETRIEVE["Semantic Context Search (Cosine Similarity)"]
        AUGMENT["Context Augmentation & Prompt Building"]
        INGEST --> EMBED --> RETRIEVE --> AUGMENT
    end

    subgraph Storage["Data Stores"]
        PG[(PostgreSQL 16 DB\nUser & Resume Metadata)]
        QDRANT[(Qdrant Vector DB\nChunk Vector Embeddings)]
    end

    subgraph Models["LLM Provider Layer"]
        LLM["Google Gemini / Groq Cloud APIs"]
    end

    SPA -->|HTTP / REST| API
    API --> AUTH
    API --> PARSER_EP
    API --> RAG_EP
    API --> MATCH_EP

    PARSER_EP --> PG
    PARSER_EP --> INGEST
    EMBED --> QDRANT
    RAG_EP --> RETRIEVE
    RETRIEVE --> QDRANT
    MATCH_EP --> Orchestrator
    Orchestrator --> LLM
    AUGMENT --> LLM
    LLM -->|Structured JSON / Text| SPA
```

---

## Project Structure

```
├── app/
│   ├── main.py                  # FastAPI app entrypoint & lifespan client closing
│   ├── agents/
│   │   ├── state.py             # LangGraph state schema definition
│   │   └── workflow.py          # Evidence, evaluation, and validation graph
│   ├── api/
│   │   ├── deps.py              # Auth dependency injection (JWT candidate verification)
│   │   ├── router.py            # Central API router
│   │   └── endpoints/
│   │       ├── auth.py          # Candidate registration, JWT token generation & rate limits
│   │       └── resumes.py       # Resume CRUD, upload, ATS scoring, JD match, and RAG chat
│   ├── core/
│   │   ├── config.py            # Validated Pydantic environment configuration
│   │   ├── http.py              # Shared httpx.AsyncClient pool & backoff retries
│   │   ├── rate_limit.py        # Per-process sliding-window limiters
│   │   ├── security.py          # Password hashing (Bcrypt) & JWT creation/decoding
│   │   ├── upload_limit.py      # Pre-multipart ASGI request-body limiter
│   │   └── ai/
│   │       ├── factory.py       # LLM provider factory
│   │       ├── prompts.py       # Centralized prompt templates & safety rules
│   │       ├── utils.py         # JSON cleanup & schema dereferencing utilities
│   │       └── providers/       # Gemini and Groq API provider implementations
│   ├── db/                      # SQLAlchemy async session & base model setup
│   ├── models/                  # User and Resume SQLAlchemy models
│   ├── schemas/                 # Pydantic request/response schemas
│   └── services/
│       ├── ats.py               # ATS feedback generator & MD5 cache
│       ├── chunker.py           # Paragraph & character-bounded text chunker
│       ├── embeddings.py        # Gemini embeddings & bounded worker batching
│       ├── rag.py               # Retrieval-Augmented Generation service
│       ├── vector_db.py         # Shared AsyncQdrantClient service layer
│       └── parsers/             # PDF and DOCX document parser implementations
├── frontend/                    # Vite + React 18 SPA Frontend Dashboard
├── docs/                        # Three concise project reference documents
├── curriculum/                  # Private lessons and interview preparation
└── tests/                       # Pytest automated unit and integration tests (94 tests)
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

# Install runtime dependencies (or requirements-oci.txt if using EMBEDDING_PROVIDER=fastembed)
pip install -r requirements.txt

# (Development only) install test dependencies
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
./.venv/bin/pytest
```
All 94 test cases across agents, API endpoints, cloud configuration, parsers, RAG, resume CRUD, security, and prompt templates execute cleanly.

For dependency, migration, frontend, and runtime checks, follow the [setup and verification runbook](docs/RUNBOOK.md). The implemented request flows, limits, and failure behavior are summarized in [Architecture](docs/ARCHITECTURE.md).

## Operational Boundaries

- The supported product is candidate self-service; there are no recruiter or job-management APIs.
- Groq can be selected for text generation, but upload and RAG embeddings still use Gemini unless `MOCK_AI=true`.
- PDF and DOCX are the only accepted upload formats. OCR, antivirus scanning, encrypted-document processing, and file-signature verification are not implemented.
- Uploaded file bytes are processed in memory and not retained. PostgreSQL stores extracted text and structured profile data; Qdrant stores chunk text and vectors.
- Rate limits and ATS caching are bounded but per process. A shared store is required for consistent multi-worker enforcement.
- Qdrant startup initialization is best effort. Write paths retry collection creation, while ATS/JD dependency failures return `503` rather than invented scores.
- PostgreSQL and Qdrant writes are ordered and compensated, not globally atomic. See the [runbook](docs/RUNBOOK.md) for the operational boundaries.
