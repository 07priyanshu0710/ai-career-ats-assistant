import hashlib
import logging
from typing import Dict, List, Optional

from app.core.ai.factory import get_llm_provider
from app.core.ai.prompts import rag_chat_system_prompt, rag_chat_user_prompt, UNTRUSTED_DATA_WARNING
from app.core.cache import LRUCache
from app.core.config import settings
from app.services.embeddings import EmbeddingsService
from app.services.vector_db import VectorDBService

logger = logging.getLogger(__name__)


class RAGRetrievalError(RuntimeError):
    """Raised when embedding generation or Qdrant retrieval fails."""


# Bounded LRU cache for identical (resume_id, query) questions so repeats
# consume 0 embedding and 0 LLM calls.
_rag_cache: LRUCache[str] = LRUCache(256)


def clear_rag_cache() -> None:
    _rag_cache.clear()


def _rag_cache_key(resume_id: int, query: str) -> str:
    raw_key = f"{resume_id}:{query.strip().lower()}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def get_cached_rag_answer(
    resume_id: int | None,
    query: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> str | None:
    if resume_id is None or history:
        return None
    return _rag_cache.get(_rag_cache_key(resume_id, query))


class RAGService:
    """
    Coordinates semantic + hybrid vector retrieval and context-grounded response generation.
    """

    def __init__(self):
        self.embeddings_service = EmbeddingsService()
        self.vector_db = VectorDBService()
        self.llm = get_llm_provider()

    async def answer_candidate_query(
        self,
        query: str,
        limit: int = 5,
        resume_id: int = None,
        raw_text: str | None = None,
        history: Optional[List[Dict[str, str]]] = None,
        candidate_summary: str | None = None,
    ) -> str:
        """
        Retrieves relevant vector chunks for a query and generates a grounded response.
        Uses a bounded query cache, short-resume direct-context fast path, hybrid
        dense+sparse Qdrant retrieval, and bounded multi-turn conversation history.
        """
        cache_key = (
            _rag_cache_key(resume_id, query)
            if resume_id is not None and not history
            else None
        )
        if cache_key is not None:
            cached = _rag_cache.get(cache_key)
            if cached is not None:
                return cached

        skip_threshold = settings.RAG_SKIP_EMBEDDINGS_BELOW_CHARS
        if (
            skip_threshold > 0
            and raw_text
            and raw_text.strip()
            and len(raw_text) <= skip_threshold
        ):
            context_string = f"--- Full Resume Context ---\n{raw_text.strip()}"
        else:
            # Embed candidate query (queries use RETRIEVAL_QUERY so query and
            # document vectors share the same semantic space)
            try:
                query_vector = await self.embeddings_service.generate_embedding(
                    query,
                    task_type="RETRIEVAL_QUERY",
                )

                # Query Qdrant for hybrid/semantic matches within the specified resume
                hits = await self.vector_db.search_resumes(
                    query_vector=query_vector,
                    limit=limit,
                    resume_id=resume_id,
                    query_text=query,
                )
            except Exception as exc:
                logger.exception("Failed to retrieve resume context for chat")
                raise RAGRetrievalError("Resume context retrieval failed") from exc

            if not hits:
                return "I cannot find the answer in the uploaded candidate profile."

            context_blocks = []
            for hit in hits:
                payload = hit.get("payload", {})
                name = payload.get("candidate_name", "Candidate")
                text = payload.get("text", "")
                if text:
                    context_blocks.append(f"--- Resume Section ({name}) ---\n{text}")

            if not context_blocks:
                return "I cannot find the answer in the uploaded candidate profile."

            context_string = "\n\n".join(context_blocks)

        if candidate_summary and candidate_summary != "No profile evidence available.":
            context_string = (
                f"--- Structured Profile Overview ---\n{candidate_summary}\n\n{context_string}"
            )

        system_prompt = rag_chat_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
        user_prompt = rag_chat_user_prompt(
            context_string=context_string,
            query=query,
            history=history,
        )

        try:
            answer = await self.llm.generate(prompt=user_prompt, system_prompt=system_prompt)
            if not answer or not answer.strip():
                return "I cannot find the answer in the uploaded candidate profile."
            if cache_key is not None and "MOCK_AI mode" not in answer:
                _rag_cache.put(cache_key, answer)
            return answer
        except Exception:
            logger.exception("Failed to generate RAG answer via LLM")
            return "I could not generate an answer right now. Please try again later."
