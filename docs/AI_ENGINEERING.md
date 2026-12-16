# AI Engineering Notes

The AI stack is intentionally broader than the minimum needed for a short resume.
It demonstrates the concepts behind provider integration, structured generation,
embeddings, vector retrieval, RAG, and bounded graph orchestration without
presenting every component as mandatory for a small application.

## Provider boundary

`LLMProvider` defines one asynchronous generation contract. The factory selects:

- Gemini for generation and native schema-constrained output;
- Groq for generation through its chat-completions interface;
- a deterministic mock provider for tests and offline development.

Text-generation selection does not select the embedding provider. Real upload
and chat flows currently use Gemini embeddings even when Groq generates text.

Prompts and provider-facing schemas live in `app/core/ai/prompts.py`. Dynamic
resume, job-description, query, and bullet content is treated as untrusted data.
JSON-schema generation constraints improve conformance, but Pydantic validation
is the application trust boundary.

## Embeddings and Qdrant

Resume text is split into bounded, overlapping chunks. The embedding service uses
`gemini-embedding-001` with 768 output dimensions:

- `RETRIEVAL_DOCUMENT` for stored resume chunks;
- `RETRIEVAL_QUERY` for chat questions.

Qdrant uses cosine similarity and stores `resume_id` in each point payload. The
filter is essential: retrieval must be both semantically relevant and scoped to
the authenticated candidate's selected resume.

Collection initialization also creates an integer payload index for `resume_id`.
This is required by Qdrant Cloud strict mode for filtered retrieval and deletion.

Qdrant is retained as a learning component because it demonstrates ingestion,
embedding task types, similarity search, metadata filtering, and vector lifecycle
management. Sending an entire short resume directly to a model would be simpler,
but would not exercise those engineering concerns.

## RAG flow

```text
question
  -> query embedding
  -> Qdrant similarity search filtered by resume_id
  -> top resume excerpts
  -> grounded prompt
  -> provider answer
```

RAG reduces unsupported answers but does not make hallucination impossible.
Useful future measurements include retrieval recall@k, answer faithfulness,
abstention accuracy, latency, and token cost.

## LangGraph flow

```mermaid
flowchart TD
    A[Prepare candidate evidence] --> B{Evidence and JD present?}
    B -- no --> F[Fail evaluation]
    B -- yes --> C[Generate score and reasoning]
    C --> D[Validate structured output]
    D -- valid --> E[Return result]
    D -- malformed once --> C
    D -- provider failure or second invalid result --> F
```

A direct function could implement this small workflow. LangGraph is retained to
demonstrate typed state, explicit nodes, conditional routing, and bounded retry.
The previous profile-repair loop was removed because upload validation already
normalizes profiles, making that branch artificial.

## Output policies

| Feature | Validation | Failure behavior |
|---|---|---|
| Resume extraction | Object checks and `ResumeSchema` | Invalid shape uses a minimal profile; transport failure aborts upload |
| ATS feedback | `ATSFeedbackResponse`, score 0–100 | `503` |
| JD match | Finite score, nonblank reasoning, score clamp | One malformed retry, then `503` |
| Bullet rewrite | Exactly three `BulletVariation` values | Request fails; original bullet is always echoed by the API |
| RAG answer | Retrieved context plus grounding prompt | Explicit no-hit or temporary-error message |

## Evaluation status

The automated suite verifies orchestration, schemas, ownership, parsing,
retrieval filters, compensation, and failure behavior. It does not establish
real-model answer quality. Before claiming production readiness, add a versioned,
privacy-reviewed dataset covering:

- extraction field accuracy and fabrication rate;
- retrieval recall and cross-owner isolation;
- RAG faithfulness and abstention;
- ATS/JD calibration, consistency, and fairness slices;
- provider latency, errors, and cost.

The current automated baseline is recorded in the deployment runbook.
