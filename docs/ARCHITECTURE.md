# Architecture

This document describes the implemented system. Code and automated tests remain
authoritative when details differ.

## System shape

```mermaid
flowchart LR
    UI[React SPA] --> API[FastAPI API]
    API --> PG[(PostgreSQL)]
    API --> PARSE[PDF/DOCX parsers]
    API --> AI[Gemini, Groq, or Mock]
    API --> EMBED[Gemini embeddings]
    EMBED --> QD[(Qdrant)]
    QD --> RAG[RAG service]
    RAG --> AI
    API --> GRAPH[LangGraph JD evaluator]
    GRAPH --> AI
```

- React provides candidate authentication, resume management, ATS analysis,
  job-description matching, bullet rewriting, and grounded chat.
- FastAPI owns HTTP validation, authentication, authorization, rate limits, and
  orchestration.
- PostgreSQL stores users, extracted resume text, and structured profiles.
- Qdrant stores resume chunks and embeddings for candidate-scoped retrieval.
- AI providers generate structured profiles, ATS feedback, JD evaluations,
  bullet rewrites, and RAG answers.

Local development uses component-based PostgreSQL/Qdrant host settings. Cloud
deployment uses one Neon `DATABASE_URL` plus a Qdrant Cloud URL and database API
key. Neon connections use asyncpg with a verified TLS context.

## Main request flows

### Resume upload

```text
bounded multipart request
  -> PDF/DOCX parsing on a worker thread
  -> structured LLM extraction and Pydantic validation
  -> PostgreSQL flush
  -> bounded chunking and embeddings
  -> Qdrant upsert tagged with resume_id
  -> PostgreSQL commit
```

If indexing or commit fails, SQL is rolled back and Qdrant cleanup is attempted.
This is compensation, not a distributed transaction.

### Grounded chat

The query is embedded with the query task type. Qdrant retrieves only chunks
matching the owned `resume_id`; those excerpts become the context for the career
advisor prompt. No search result produces an explicit not-found response.

### Job-description match

LangGraph prepares deterministic candidate evidence, generates a structured
score and reasoning, and validates the output. Malformed output is retried once.
Provider failure or a second invalid result returns `503`; no score is invented.

## API surface

All paths below are prefixed by `/api/v1`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/register` | Create a candidate account |
| POST | `/auth/token` | Obtain a bearer token |
| GET | `/resumes` | List owned resumes |
| POST | `/resumes/upload` | Parse and index a PDF or DOCX resume |
| GET | `/resumes/{id}` | Read an owned resume profile |
| DELETE | `/resumes/{id}` | Delete vectors, then the SQL record |
| POST | `/resumes/{id}/chat` | Ask a grounded resume question |
| POST | `/resumes/{id}/ats-feedback` | Generate validated ATS guidance |
| POST | `/resumes/{id}/match-jd` | Evaluate resume evidence against a JD |
| POST | `/resumes/{id}/optimize-bullet` | Generate exactly three bullet rewrites |

Interactive request and response schemas are available from `/docs` while the
backend is running.

## Trust and resource boundaries

- JWT authentication and ownership checks protect every resume-specific route.
- Uploads accept `.pdf` and `.docx`, default to 10 MiB, cap extracted text at
  200,000 characters, and cap one resume at 500 embedding chunks.
- Login and registration limits are process-local. AI endpoints share a
  process-local 30-request-per-minute limiter.
- Untrusted document and user text is delimited in prompts. Provider JSON is
  still parsed and validated by the application.
- ATS and JD scoring fail closed when their structured output is unavailable.
- Original file bytes are not retained, but PostgreSQL text and Qdrant payloads
  contain personal data.

## Deliberate limitations

This is a portfolio application, not a production hiring platform. It has no
OCR, malware scanning, distributed rate limiter, job queue, vector reconciliation
worker, audit trail, retention automation, or measured fairness/calibration
report. Rate limits and the ATS cache are per process.
