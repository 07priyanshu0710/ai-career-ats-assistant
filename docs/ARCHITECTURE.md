# Architecture

This document describes the implemented system. Code and automated tests remain
authoritative when details differ.

## System shape

```mermaid
flowchart LR
    UI[React SPA] --> API[FastAPI API]
    API --> PG[(PostgreSQL)]
    API --> PARSE[PDF/DOCX parsers]
    API --> AI[OpenRouter, Groq, Gemini, or Mock]
    API --> EMBED[FastEmbed, OpenRouter, or Gemini embeddings]
    EMBED --> QD[(Qdrant)]
    QD --> RAG[RAG service]
    RAG --> AI
    API --> GRAPH[LangGraph JD evaluator]
    GRAPH --> AI
```

- React provides candidate authentication, resume management, parsed profile editing,
  ATS analysis with parsability diagnostics, single/batch JD matching & history,
  bullet rewriting with tailored DOCX export, cover letter/STAR prep, application
  tracking, and multi-turn SSE chat.
- FastAPI owns HTTP validation, authentication, ownership authorization, rate
  limits, PostgreSQL-persisted daily AI budgets, and orchestration.
- PostgreSQL stores users, extracted resume text, structured profiles, persisted
  ATS feedback (`resume.ats_feedback`), JD match history (`jdevaluation`), daily
  quota counters (`dailyquota`), and tracked applications (`applicationentry`).
- Qdrant stores resume chunks with dense + hashed sparse vectors for hybrid RRF
  retrieval scoped to `resume_id`.
- AI providers generate structured profiles, ATS feedback, JD evaluations,
  bullet rewrites, and RAG answers.

Local development uses component-based PostgreSQL/Qdrant host settings (or Docker
Compose). Cloud deployment uses either Oracle Cloud (`docker-compose.prod.yml`
behind Caddy) or Render + Neon `DATABASE_URL` + Qdrant Cloud (`QDRANT_URL` and
`QDRANT_API_KEY`). Neon connections use `asyncpg` with a verified TLS context.

## Main request flows

### Resume upload

```text
bounded multipart request (UploadBodyLimitMiddleware)
  -> PDF/DOCX parsing on a worker thread (100 MB DOCX zip-bomb guard)
  -> structured LLM extraction (+ optional ATS feedback if COMBINED_UPLOAD_ATS=true)
  -> Pydantic validation (malformed/non-JSON falls back to minimal profile)
  -> PostgreSQL flush (filename capped at 500 chars preserving extension)
  -> bounded chunking and embeddings (FastEmbed, OpenRouter batch, or Gemini)
  -> Qdrant collection dimension check & upsert tagged with resume_id
  -> PostgreSQL commit
```

If indexing or commit fails, SQL is rolled back and Qdrant cleanup is attempted.
This is compensation, not a distributed transaction.

### Grounded chat

If `RAG_SKIP_EMBEDDINGS_BELOW_CHARS > 0` and the resume text fits within that
threshold, the full resume text is passed directly to the career advisor prompt.
Otherwise, the query is embedded (`RETRIEVAL_QUERY`) and Qdrant retrieves only
chunks matching the owned `resume_id`. Identical `(resume_id, query)` pairs hit
`_rag_cache` without consuming daily AI quota. Embedding or Qdrant outages raise
`RAGRetrievalError` and return HTTP `503`.

### Job-description match

Single JD matching uses LangGraph to prepare deterministic candidate evidence
(including experience dates and degree major/year), generate a structured score
and reasoning (`allow_inf_nan=False`), and validate the output. Malformed output
is retried once; provider failure or a second invalid result returns `503`. Batch
matching (`POST /resumes/{id}/match-jds`) evaluates up to 5 JDs in one LLM call.

## API surface

All paths below are prefixed by `/api/v1` (except health and root endpoints):

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Service welcome/status payload |
| GET | `/health` | Lightweight liveness check |
| GET | `/health/dependencies` | Read-only PostgreSQL + Qdrant readiness check (`503` if degraded) |
| POST | `/auth/register` | Create a candidate account |
| POST | `/auth/token` | Obtain a bearer token |
| GET | `/auth/me` | Fetch authenticated user info |
| DELETE | `/auth/me` | Delete account, owned resumes, and Qdrant vectors |
| GET | `/resumes` | List owned resumes (paginated `limit`/`offset`) |
| POST | `/resumes/upload` | Parse and index a PDF or DOCX resume |
| GET | `/resumes/{id}` | Read an owned resume profile and cached ATS feedback |
| PATCH | `/resumes/{id}` | Update an owned resume profile and re-index Qdrant vectors |
| DELETE | `/resumes/{id}` | Delete vectors, then the SQL record |
| POST | `/resumes/{id}/chat` | Ask a grounded multi-turn resume question |
| POST | `/resumes/{id}/ats-feedback` | Return persisted or fresh (`?force=true`) ATS guidance |
| POST | `/resumes/{id}/match-jd` | Evaluate resume against one JD and save match history |
| GET | `/resumes/{id}/match-history` | List saved JD evaluations for an owned resume |
| DELETE | `/resumes/{id}/match-history/{eval_id}` | Delete one saved JD evaluation |
| POST | `/resumes/{id}/match-jds` | Evaluate up to 5 JDs in one LLM call |
| POST | `/resumes/{id}/optimize-bullet` | Generate 3 STAR rewrites for one bullet |
| POST | `/resumes/{id}/optimize-bullets` | Generate 3 STAR rewrites for up to 10 bullets in one LLM call |
| POST | `/resumes/{id}/export-docx` | Export single-column ATS DOCX with optional tailored bullets |
| POST | `/resumes/{id}/cover-letter` | Generate a JD-grounded cover letter |
| POST | `/resumes/{id}/interview-prep` | Generate tailored STAR interview questions |
| GET/POST/PATCH/DELETE | `/applications` | Manage candidate job application tracker entries |

Interactive request and response schemas are available from `/docs`.

## Trust and resource boundaries

- JWT authentication and ownership checks (`get_owned_resume`) protect every
  resume-specific route; `resume.user_id` is indexed in PostgreSQL.
- Login rate limits check `ip:email` before database lookup or `bcrypt` work,
  and password hashing/verification runs in a worker thread (`anyio.to_thread.run_sync`).
- Uploads accept `.pdf` and `.docx`, default to 10 MiB, cap extracted text at
  200,000 characters, and cap one resume at 500 embedding chunks.
- Batch endpoints bound both list length and item length (`bullet_points`: max 10
  items × 2,000 chars; `job_descriptions`: max 5 items × 10,000 chars).
- Login and registration limits are process-local (`10/min`). AI endpoints share
  a process-local `30/min` limiter plus optional UTC-day `AI_DAILY_GLOBAL_LIMIT`
  and `AI_DAILY_USER_LIMIT` caps (checked atomically so a throttled user cannot
  drain the global budget).
- Untrusted document and user text is delimited in XML tags (with tag breakout
  sanitization) inside prompts. Provider JSON is parsed and validated by
  Pydantic at the application boundary.
- ATS, JD, bullet optimization, cover letter, interview prep, and RAG retrieval
  errors return `503` rather than invented scores or raw `500` crashes.
- Original file bytes are not retained, but PostgreSQL text and Qdrant payloads
  contain personal data (`DELETE /api/v1/auth/me` removes both).

## Deliberate limitations

This is a personal learning and portfolio application, not a production hiring
platform. It has no OCR, malware scanning, distributed rate limiter, job queue,
vector reconciliation worker, audit trail, retention automation, or measured
fairness/calibration report. Rate limits, daily AI quotas, and LRU caches are per
process.
