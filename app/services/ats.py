import hashlib
import json
import logging
from typing import Any, Callable, Dict
from app.agents.workflow import build_candidate_summary
from app.core.ai.factory import get_llm_provider
from app.core.ai.prompts import (
    ATS_FEEDBACK_SCHEMA,
    ats_feedback_system_prompt,
    ats_feedback_user_prompt,
    UNTRUSTED_DATA_WARNING,
)
from app.core.ai.utils import extract_json
from app.core.cache import LRUCache
from app.schemas.resume import ATSFeedbackResponse
from app.services.ats_diagnostics import compute_deterministic_ats_signals

logger = logging.getLogger(__name__)


class ATSGenerationError(RuntimeError):
    """Raised when ATS feedback cannot be generated or validated."""

# Bounded in-memory cache for ATS evaluations: hash -> result dict.
# Note: this cache is per-process. With multiple uvicorn workers each worker
# keeps its own copy, so duplicate LLM calls are only deduped within a worker.
_ats_cache: LRUCache[Dict[str, Any]] = LRUCache(128)


class ATSService:
    def __init__(self):
        self.llm = get_llm_provider()

    async def generate_ats_feedback(
        self,
        parsed_data: Dict[str, Any],
        raw_text: str = "",
        layout_diagnostics: Dict[str, Any] | None = None,
        *,
        force: bool = False,
        before_evaluation: Callable[[], None] | None = None,
    ) -> Dict[str, Any]:
        """
        Evaluates a resume's structure, skills, and formatting, returning an ATSFeedbackResponse.
        Combines deterministic parsability diagnostics with LLM guidance and a bounded hash cache.
        """
        cache_key = hashlib.md5(
            (
                json.dumps(parsed_data, sort_keys=True)
                + raw_text
                + json.dumps(layout_diagnostics or {}, sort_keys=True)
            ).encode("utf-8")
        ).hexdigest()

        cached = None if force else _ats_cache.get(cache_key)
        if cached is not None:
            logger.info("Returning cached ATS feedback for resume content key %s", cache_key)
            return cached

        if before_evaluation is not None:
            before_evaluation()

        det = compute_deterministic_ats_signals(
            parsed_data=parsed_data,
            raw_text=raw_text,
            layout_diagnostics=layout_diagnostics,
        )
        layout_prompt_note = det["diagnostics_summary"]
        if det["parsability_warnings"]:
            layout_prompt_note += " Warnings: " + "; ".join(det["parsability_warnings"])

        system_prompt = ats_feedback_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
        resume_summary = build_candidate_summary(parsed_data)
        prompt = ats_feedback_user_prompt(
            resume_summary=resume_summary,
            raw_text=raw_text,
            layout_summary=layout_prompt_note,
        )

        try:
            response_json_str = await self.llm.generate(
                prompt=prompt,
                system_prompt=system_prompt,
                response_schema=ATS_FEEDBACK_SCHEMA
            )
            result_dict = extract_json(response_json_str)
            # Always use server-computed deterministic signals so the LLM cannot override them.
            result_dict["deterministic_score"] = det["deterministic_score"]
            result_dict["parsability_warnings"] = det["parsability_warnings"]
            # Validate the structure before caching/returning so a malformed
            # LLM response (missing score, suggestions, ...) never reaches the
            # frontend or poisons the cache.
            validated = ATSFeedbackResponse.model_validate(result_dict)
            result_dict = validated.model_dump()
            _ats_cache.put(cache_key, result_dict)
            return result_dict
        except Exception as e:
            logger.exception("Failed to generate ATS feedback via LLM")
            raise ATSGenerationError("ATS feedback generation failed") from e
