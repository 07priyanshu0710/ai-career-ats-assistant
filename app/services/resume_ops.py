import logging
import math
from typing import Any, Dict, List

from fastapi import HTTPException, UploadFile, status
from pydantic import ValidationError

from app.core.ai.utils import extract_json
from app.schemas.resume import (
    ATSFeedbackResponse,
    BatchJDMatchItem,
    BulletOptimizationResponse,
    ResumeSchema,
)
from app.services.ats_diagnostics import compute_deterministic_ats_signals, compute_jd_overlap, merge_keywords

logger = logging.getLogger(__name__)


def fallback_profile(email: str) -> dict[str, Any]:
    """Minimal profile used when the LLM returns unusable extraction output."""
    return {
        "name": email.split("@")[0].replace(".", " ").replace("_", " ").title(),
        "summary": None,
        "contact": {
            "email": email,
            "phone": None,
            "location": None,
            "linkedin": None,
            "github": None,
            "website": None,
        },
        "education": [],
        "experience": [],
        "projects": [],
        "certifications": [],
        "skills": {"hard_skills": [], "soft_skills": []},
    }


async def read_bounded_upload(file: UploadFile, max_bytes: int, max_mb: int) -> bytes:
    """Read an uploaded file in chunks while enforcing the byte size limit."""
    try:
        if file.size and file.size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Uploaded file exceeds maximum allowed size of {max_mb} MB.",
            )
        chunks = []
        total = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Uploaded file exceeds maximum allowed size of {max_mb} MB.",
                )
            chunks.append(chunk)
        return b"".join(chunks)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to read file payload: {str(e)}",
        )


def parse_upload_ai_output(
    json_output_str: str,
    fallback_email: str,
    raw_text: str = "",
    layout_diagnostics: Dict[str, Any] | None = None,
) -> tuple[Dict[str, Any], Dict[str, Any] | None]:
    """Parse and validate upload extraction (and optional ATS feedback) with safe fallback."""
    ats_feedback: Dict[str, Any] | None = None
    try:
        raw_parsed = extract_json(json_output_str)
    except ValueError:
        logger.warning("LLM returned non-JSON text for resume extraction; using fallback profile.")
        raw_parsed = None

    if isinstance(raw_parsed, dict) and "profile" in raw_parsed:
        profile_candidate = raw_parsed.get("profile")
        ats_candidate = raw_parsed.get("ats_feedback")
        if isinstance(ats_candidate, dict):
            try:
                ats_feedback = ATSFeedbackResponse.model_validate(ats_candidate).model_dump()
            except ValidationError as ats_err:
                logger.warning(
                    "Combined upload ATS output invalid (%s); will generate lazily if requested.",
                    ats_err,
                )
                ats_feedback = None
    else:
        profile_candidate = raw_parsed

    if not isinstance(profile_candidate, dict):
        logger.warning(
            "LLM returned non-object JSON for resume extraction (%s); using fallback profile.",
            type(profile_candidate).__name__,
        )
        parsed_data = fallback_profile(fallback_email)
    elif "properties" in profile_candidate or "$defs" in profile_candidate:
        logger.warning("LLM returned schema metadata instead of populated candidate fields.")
        parsed_data = fallback_profile(fallback_email)
    else:
        try:
            parsed_data = ResumeSchema.model_validate(profile_candidate).model_dump()
        except ValidationError as validation_error:
            logger.warning(
                "LLM returned an invalid candidate profile (%s); using fallback profile.",
                validation_error,
            )
            parsed_data = fallback_profile(fallback_email)

    if not parsed_data.get("name") or str(parsed_data.get("name")).lower() in ("unknown", "null", "none"):
        parsed_data["name"] = fallback_email.split("@")[0].replace(".", " ").replace("_", " ").title()

    if ats_feedback is not None:
        det = compute_deterministic_ats_signals(
            parsed_data=parsed_data,
            raw_text=raw_text,
            layout_diagnostics=layout_diagnostics,
        )
        # Always use server-computed deterministic signals so the LLM cannot override them.
        ats_feedback["deterministic_score"] = det["deterministic_score"]
        ats_feedback["parsability_warnings"] = det["parsability_warnings"]

    return parsed_data, ats_feedback


def order_batch_entries(items_raw: Any, count: int) -> List[Dict[str, Any]]:
    """
    Validate and align batch LLM response items to the input order.

    Only maps by `index` when the model returned the exact zero-based index set
    `{0, ..., count - 1}`; otherwise falls back to positional order so 1-based or
    duplicate model indices cannot duplicate results.
    """
    if (
        not isinstance(items_raw, list)
        or len(items_raw) != count
        or not all(isinstance(item, dict) for item in items_raw)
    ):
        raise ValueError("Batch evaluation item count or shape mismatch")

    by_index = {item.get("index"): item for item in items_raw}
    if len(by_index) == count and set(by_index) == set(range(count)):
        return [by_index[idx] for idx in range(count)]
    return list(items_raw)


def parse_batch_jd_results(
    raw: str,
    cleaned_jds: List[str],
    parsed_data: Dict[str, Any] | None = None,
    raw_text: str = "",
) -> List[BatchJDMatchItem]:
    """Parse and validate batch JD compatibility results."""
    parsed = extract_json(raw)
    items_raw = parsed.get("results") if isinstance(parsed, dict) else None
    ordered = order_batch_entries(items_raw, len(cleaned_jds))

    results: List[BatchJDMatchItem] = []
    for idx, (jd_text, entry) in enumerate(zip(cleaned_jds, ordered)):
        raw_score = float(entry["score"])
        if not math.isfinite(raw_score):
            raise ValueError(f"Non-finite score for JD index {idx}")
        score = max(0.0, min(100.0, raw_score))
        reasoning = str(entry.get("reasoning", "")).strip()
        if not reasoning:
            raise ValueError(f"Blank reasoning for JD index {idx}")
        overlap = (
            compute_jd_overlap(parsed_data, jd_text, raw_text=raw_text)
            if parsed_data is not None
            else {"matched_skills": [], "missing_keywords": [], "deterministic_score": None}
        )
        matched = merge_keywords(entry.get("matched_skills") or [], overlap["matched_skills"])
        missing = merge_keywords(entry.get("missing_keywords") or [], overlap["missing_keywords"])
        preview = jd_text[:100] + ("..." if len(jd_text) > 100 else "")
        results.append(
            BatchJDMatchItem(
                index=idx,
                job_description_preview=preview,
                match_score=score,
                evaluation_reasoning=reasoning,
                deterministic_score=overlap["deterministic_score"],
                matched_skills=matched,
                missing_keywords=missing,
            )
        )
    return results


def parse_batch_bullet_results(
    raw: str, cleaned_bullets: List[str]
) -> List[BulletOptimizationResponse]:
    """Parse and validate batch bullet optimization results."""
    data = extract_json(raw)
    items_raw = (
        data if isinstance(data, list)
        else data.get("results") if isinstance(data, dict)
        else None
    )
    ordered = order_batch_entries(items_raw, len(cleaned_bullets))

    return [
        BulletOptimizationResponse(
            original_bullet=bullet,
            optimized_variations=entry.get("optimized_variations", []),
        )
        for bullet, entry in zip(cleaned_bullets, ordered)
    ]
