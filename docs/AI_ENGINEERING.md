# AI Engineering Notes

The AI stack is intentionally broader than the minimum needed for a short resume.
It demonstrates the concepts behind provider integration, structured generation,
embeddings, vector retrieval, RAG, and bounded graph orchestration without
presenting every component as mandatory for a small application.

## Provider boundary

`LLMProvider` defines one asynchronous generation contract. The factory selects:

- **OpenRouter** (`OpenRouterProvider`): OpenAI-compatible Chat Completions with
  single-request `models` fallback routing (up to 3 models), `reasoning` token
  capping, optional `OPENROUTER_CHAT_MODEL` for unstructured chat, and per-process
  concurrency gating (`OPENROUTER_MAX_CONCURRENCY`);
- **Groq** (`GroqProvider`): OpenAI-compatible endpoint with GPT-OSS native JSON
  Schema / reasoning effort controls and per-process concurrency gating
  (`GROQ_MAX_CONCURRENCY`);
- **Gemini** (`GeminiProvider`): Google Gemini REST API with native
  `responseSchema` support;
- **Mock** (`MockProvider`): deterministic offline JSON/text responses when
  `MOCK_AI=true`.

Text-generation selection (`LLM_PROVIDER`) and embedding selection
(`EMBEDDING_PROVIDER`) are independent.

Prompts and provider-facing schemas live in `app/core/ai/prompts.py`. Dynamic
resume, job-description, query, and bullet content is treated as untrusted data.
JSON-schema generation constraints improve conformance, but Pydantic validation
is the application trust boundary.

## Embeddings and Qdrant

Resume text is split into bounded, overlapping paragraphs/chunks (`EMBEDDING_CHUNK_SIZE`,
`EMBEDDING_CHUNK_OVERLAP`). `EmbeddingsService` supports three providers:

- `fastembed`: local CPU/ARM64 ONNX execution (`BAAI/bge-small-en-v1.5`, 384
  dimensions, 0 external API calls, pre-warmed at startup);
- `openrouter`: batched `/api/v1/embeddings` calls (up to 50 chunks per request);
- `gemini`: `gemini-embedding-001` (768 dimensions) using `RETRIEVAL_DOCUMENT`
  for stored chunks and `RETRIEVAL_QUERY` for chat queries.

Qdrant uses cosine similarity and stores `resume_id` in each point payload.
Collection initialization verifies that any existing collection matches
`QDRANT_VECTOR_SIZE` and creates an integer payload index for `resume_id` (required
by Qdrant Cloud strict mode for filtered retrieval and deletion). Deleting a
resume when the collection does not exist yet is treated as a clean no-op.

## RAG flow

```text
question
  -> cache lookup (_rag_cache, 0 quota consumed on hit)
  -> [if short-resume fast path disabled/exceeded]:
       query embedding (RETRIEVAL_QUERY)
       -> Qdrant similarity search filtered by resume_id
       -> top resume excerpts
  -> grounded prompt
  -> provider answer
```

If `RAG_SKIP_EMBEDDINGS_BELOW_CHARS > 0` and the resume text is at or below that
threshold, retrieval is skipped and the full text is supplied as context.
Embedding or Qdrant failures raise `RAGRetrievalError` (mapped to HTTP `503`).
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

`build_candidate_summary` preserves employment dates (`start_date`, `end_date`),
degree `major`, and `graduation_year`, and is shared between LangGraph JD
evaluation and `ATSService`. A direct function could implement this small
workflow; LangGraph is retained to demonstrate typed state, explicit nodes,
conditional routing, and bounded retry.

## Output policies

| Feature | Validation | Failure behavior |
|---|---|---|
| Resume extraction | `extract_json` + object checks + `ResumeSchema` | Invalid/non-JSON shape falls back to minimal profile; transport failure aborts upload (`500`) |
| Combined upload ATS | `ATSFeedbackResponse`, score 0–100 | Invalid ATS slice is ignored and generated lazily on `/ats-feedback` |
| Lazy ATS feedback | `ATSFeedbackResponse`, score 0–100 | `503` (`ATSGenerationError`) |
| Single JD match | Finite score (`allow_inf_nan=False`), nonblank reasoning, clamp 0–100 | One malformed retry, then `503` |
| Batch JD match (≤5) | Exact count, positional/0-based index check, finite score, nonblank reasoning | `503` |
| Bullet rewrite (single & ≤10 batch) | Exactly three `BulletVariation` values per item | `503`; original bullet is always echoed by the API |
| RAG answer | Retrieved context (or short-resume context) + grounding prompt | `503` on retrieval failure; explicit fallback on no-hit or LLM error |

## Evaluation status

The automated suite (124 tests) verifies orchestration, schemas, ownership,
lockout/quota enforcement, batch alignment, parsing, retrieval filters,
compensation, and failure behavior. It does not establish real-model answer
quality. Before claiming production readiness, add a versioned, privacy-reviewed
dataset covering:

- extraction field accuracy and fabrication rate;
- retrieval recall and cross-owner isolation;
- RAG faithfulness and abstention;
- ATS/JD calibration, consistency, and fairness slices;
- provider latency, errors, and cost.

The current automated baseline is recorded in the deployment runbook.
