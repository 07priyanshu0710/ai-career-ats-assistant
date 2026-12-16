import hashlib
import json
import logging
import os
from typing import Any, Dict, List

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.agents.workflow import _build_candidate_summary, app_graph
from app.api.deps import get_current_user, get_owned_resume
from app.core.ai.factory import get_llm_provider
from app.core.ai.prompts import (
    BATCH_BULLET_OPTIMIZATION_SCHEMA,
    BATCH_EVALUATOR_SCHEMA,
    BULLET_OPTIMIZATION_SCHEMA,
    COMBINED_UPLOAD_ATS_SCHEMA,
    RESUME_EXTRACTION_SCHEMA,
    UNTRUSTED_DATA_WARNING,
    batch_bullet_optimizer_system_prompt,
    batch_bullet_optimizer_user_prompt,
    batch_evaluator_system_prompt,
    batch_evaluator_user_prompt,
    bullet_optimizer_system_prompt,
    bullet_optimizer_user_prompt,
    combined_upload_ats_system_prompt,
    combined_upload_ats_user_prompt,
    resume_extraction_system_prompt,
    resume_extraction_user_prompt,
)
from app.core.ai.utils import extract_json
from app.core.cache import LRUCache
from app.core.config import settings
from app.core.rate_limit import DailyQuotaLimiter, RateLimiter, reject_if_limited
from app.db.session import get_db
from app.models.resume import Resume
from app.models.user import User
from app.schemas.resume import (
    ATSFeedbackResponse,
    BatchBulletOptimizationRequest,
    BatchBulletOptimizationResponse,
    BatchJDMatchRequest,
    BatchJDMatchResponse,
    BulletOptimizationRequest,
    BulletOptimizationResponse,
    ChatRequest,
    ChatResponse,
    JDMatchRequest,
    JDMatchResponse,
    ResumeDetail,
    ResumeSummary,
)
from app.services.ats import ATSGenerationError, ATSService
from app.services.chunker import chunk_text
from app.services.embeddings import EmbeddingsService
from app.services.parsers.factory import ParserFactory
from app.services.rag import RAGRetrievalError, RAGService, get_cached_rag_answer
from app.services.resume_ops import (
    parse_batch_bullet_results,
    parse_batch_jd_results,
    parse_upload_ai_output,
    read_bounded_upload,
)
from app.services.vector_db import VectorDBService

logger = logging.getLogger(__name__)

router = APIRouter()

# LLM-backed endpoints are the main abuse/spend surface: cap attempts per
# client while keeping honest single-user usage comfortably under the limit.
llm_limiter = RateLimiter(limit=30, window_seconds=60)
daily_ai_quota = DailyQuotaLimiter()

_MAX_ENDPOINT_CACHE = 128
_bullet_cache: LRUCache[Dict[str, Any]] = LRUCache(_MAX_ENDPOINT_CACHE)
_batch_bullet_cache: LRUCache[Dict[str, Any]] = LRUCache(_MAX_ENDPOINT_CACHE)
_jd_cache: LRUCache[Dict[str, Any]] = LRUCache(_MAX_ENDPOINT_CACHE)
_batch_jd_cache: LRUCache[Dict[str, Any]] = LRUCache(_MAX_ENDPOINT_CACHE)


def clear_endpoint_caches() -> None:
    _bullet_cache.clear()
    _batch_bullet_cache.clear()
    _jd_cache.clear()
    _batch_jd_cache.clear()


def _enforce_daily_ai_budget(user_id: int) -> None:
    """Enforce optional UTC-day global and per-user AI call budgets."""
    if settings.MOCK_AI:
        return
    if daily_ai_quota.would_exceed("global", settings.AI_DAILY_GLOBAL_LIMIT):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily AI service budget reached. Please try again tomorrow.",
        )
    if daily_ai_quota.would_exceed(f"user:{user_id}", settings.AI_DAILY_USER_LIMIT):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Your daily AI request limit has been reached. Please try again tomorrow.",
        )
    daily_ai_quota.consume("global", settings.AI_DAILY_GLOBAL_LIMIT)
    daily_ai_quota.consume(f"user:{user_id}", settings.AI_DAILY_USER_LIMIT)


@router.get("", response_model=List[ResumeSummary])
async def list_resumes(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List the authenticated candidate's resumes, newest first."""
    result = await db.execute(
        select(Resume.id, Resume.filename, Resume.parsed_data, Resume.created_at)
        .where(Resume.user_id == current_user.id)
        .order_by(Resume.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    resumes = result.all()
    return [
        ResumeSummary(
            id=resume_id,
            filename=filename,
            candidate_name=(parsed_data or {}).get("name") if isinstance(parsed_data, dict) else None,
            created_at=created_at,
        )
        for resume_id, filename, parsed_data, created_at in resumes
    ]


async def _run_bullet_optimizer(request: Request, req: BulletOptimizationRequest, user_id: int):
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    if not req.bullet_point or not req.bullet_point.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bullet point text must not be empty.",
        )

    cache_raw = f"{req.bullet_point.strip()}||{(req.target_job_description or '').strip()}"
    cache_key = hashlib.sha256(cache_raw.encode("utf-8")).hexdigest()
    cached = _bullet_cache.get(cache_key)
    if cached is not None:
        return BulletOptimizationResponse.model_validate(cached)

    _enforce_daily_ai_budget(user_id)

    try:
        llm = get_llm_provider()
        system_prompt = bullet_optimizer_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
        prompt = bullet_optimizer_user_prompt(
            bullet_point=req.bullet_point,
            target_job_description=req.target_job_description,
        )

        response_json_str = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            response_schema=BULLET_OPTIMIZATION_SCHEMA,
        )
        data = extract_json(response_json_str)

        variations = data.get("optimized_variations") if isinstance(data, dict) else data
        result = BulletOptimizationResponse(
            original_bullet=req.bullet_point,
            optimized_variations=variations if isinstance(variations, list) else [],
        )
        if not settings.MOCK_AI:
            _bullet_cache.put(cache_key, result.model_dump())
        return result
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to optimize bullet point")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to generate bullet point variations. Please try again later.",
        )


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_resume(
    request: Request,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Upload a resume (PDF or DOCX), parse the text, structure candidate details,
    persist the record to PostgreSQL, and index vector embeddings in Qdrant.
    """
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    raw_filename = os.path.basename(file.filename or "")
    stem, ext = os.path.splitext(raw_filename)
    ext = ext.lower()
    filename = f"{stem[:500 - len(ext)]}{ext}" if len(raw_filename) > 500 else raw_filename
    if ext not in (".pdf", ".docx"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Only PDF and DOCX files are allowed.",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    file_bytes = await read_bounded_upload(file, max_bytes, settings.MAX_UPLOAD_SIZE_MB)

    try:
        parser = ParserFactory.get_parser(filename)
        raw_text = await anyio.to_thread.run_sync(parser.extract_text, file_bytes)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to parse text from file: {str(e)}",
        )

    clean_text_check = raw_text.strip()
    if len(clean_text_check) < 5 or (clean_text_check.startswith("Links:") and len(clean_text_check) < 40):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded resume contains no extractable text stream.",
        )
    if len(raw_text) > settings.MAX_EXTRACTED_TEXT_CHARS:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                "The extracted resume text exceeds the processing limit of "
                f"{settings.MAX_EXTRACTED_TEXT_CHARS} characters."
            ),
        )

    _enforce_daily_ai_budget(current_user.id)
    try:
        llm = get_llm_provider()
        if settings.COMBINED_UPLOAD_ATS:
            system_prompt = combined_upload_ats_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
            prompt = combined_upload_ats_user_prompt(raw_text)
            schema = COMBINED_UPLOAD_ATS_SCHEMA
        else:
            system_prompt = resume_extraction_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
            prompt = resume_extraction_user_prompt(raw_text)
            schema = RESUME_EXTRACTION_SCHEMA

        json_output_str = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            response_schema=schema,
        )
        parsed_data, ats_feedback = parse_upload_ai_output(json_output_str, current_user.email)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to parse structured resume data")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process resume details. Please try again later.",
        )

    try:
        resume = Resume(
            user_id=current_user.id,
            filename=filename,
            raw_text=raw_text,
            parsed_data=parsed_data,
            ats_feedback=ats_feedback,
        )
        db.add(resume)
        await db.flush()
    except Exception as e:
        await db.rollback()
        logger.error("Failed to save resume record to database: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save resume record. Please try again later.",
        )

    vector_db = VectorDBService()
    commit_completed = False
    try:
        text_chunks = chunk_text(
            raw_text,
            chunk_size=settings.EMBEDDING_CHUNK_SIZE,
            chunk_overlap=settings.EMBEDDING_CHUNK_OVERLAP,
        ) or [raw_text]
        if len(text_chunks) > settings.MAX_EMBEDDING_CHUNKS:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=(
                    "The resume requires too many embedding chunks "
                    f"({len(text_chunks)} > {settings.MAX_EMBEDDING_CHUNKS})."
                ),
            )

        name = parsed_data.get("name") or "Unknown"
        email = (parsed_data.get("contact") or {}).get("email") or ""
        metadata = {"name": name, "candidate_name": name, "email": email, "filename": filename}

        embeddings_service = EmbeddingsService()
        vectors = await embeddings_service.generate_embeddings_batch(text_chunks)
        await vector_db.upsert_chunks(
            chunks=list(zip(text_chunks, vectors)),
            resume_id=resume.id,
            metadata=metadata,
        )
        await db.commit()
        commit_completed = True
    except HTTPException:
        await db.rollback()
        raise
    except Exception as e:
        await db.rollback()
        logger.error("Failed to finalize resume %s: %s", resume.id, e)
        if not commit_completed:
            try:
                await vector_db.delete_resume_points(resume_id=resume.id)
            except Exception as cleanup_error:
                logger.warning("Failed to clean up Qdrant points for resume %s: %s", resume.id, cleanup_error)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to index resume. Please try again later.",
        )

    return {
        "id": resume.id,
        "filename": filename,
        "parsed_profile": parsed_data,
        "ats_feedback": ats_feedback,
        "has_ats_feedback": ats_feedback is not None,
    }


@router.get("/{resume_id}", response_model=ResumeDetail)
async def get_resume(
    resume: Resume = Depends(get_owned_resume),
):
    """Fetch one of the authenticated candidate's resumes."""
    validated_ats = None
    if isinstance(resume.ats_feedback, dict):
        try:
            validated_ats = ATSFeedbackResponse.model_validate(resume.ats_feedback)
        except ValidationError:
            validated_ats = None
    return ResumeDetail(
        id=resume.id,
        filename=resume.filename,
        parsed_profile=resume.parsed_data or {},
        ats_feedback=validated_ats,
        created_at=resume.created_at,
    )


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume: Resume = Depends(get_owned_resume),
    db: AsyncSession = Depends(get_db),
):
    """Delete one of the authenticated candidate's resumes (row + vector points)."""
    try:
        vector_db = VectorDBService()
        await vector_db.delete_resume_points(resume_id=resume.id)
    except Exception as e:
        logger.error("Failed to remove vector points for resume %s: %s", resume.id, e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Resume deletion is temporarily unavailable. Please try again later.",
        )

    try:
        await db.delete(resume)
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to delete resume row %s after vector cleanup", resume.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete resume. Please try again later.",
        )
    return None


@router.post("/{resume_id}/chat", response_model=ChatResponse)
async def chat_with_resume(
    request: Request,
    chat_in: ChatRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Query specific details of a resume using the RAG Service."""
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    if not chat_in.query.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query must not be empty.",
        )

    if get_cached_rag_answer(resume.id, chat_in.query) is None:
        _enforce_daily_ai_budget(resume.user_id or 0)

    rag_service = RAGService()
    try:
        answer = await rag_service.answer_candidate_query(
            query=chat_in.query,
            resume_id=resume.id,
            raw_text=resume.raw_text,
        )
    except RAGRetrievalError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Resume search is temporarily unavailable. Please try again later.",
        )
    return ChatResponse(answer=answer)


@router.post("/{resume_id}/ats-feedback", response_model=ATSFeedbackResponse)
async def get_resume_ats_feedback(
    request: Request,
    resume: Resume = Depends(get_owned_resume),
    db: AsyncSession = Depends(get_db),
):
    """
    Get detailed ATS optimization feedback and score for a candidate's resume.
    Returns persisted feedback from PostgreSQL when available (0 LLM calls).
    """
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    if isinstance(resume.ats_feedback, dict):
        try:
            return ATSFeedbackResponse.model_validate(resume.ats_feedback)
        except ValidationError:
            pass

    _enforce_daily_ai_budget(resume.user_id or 0)

    ats_service = ATSService()
    try:
        feedback = await ats_service.generate_ats_feedback(
            parsed_data=resume.parsed_data or {},
            raw_text=resume.raw_text or "",
        )
    except ATSGenerationError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ATS feedback is temporarily unavailable.",
        )

    if not settings.MOCK_AI:
        try:
            resume.ats_feedback = feedback
            await db.commit()
        except Exception:
            await db.rollback()
            logger.warning("Failed to persist ATS feedback for resume %s", resume.id)

    return feedback


@router.post("/{resume_id}/match-jd", response_model=JDMatchResponse)
async def match_resume_to_jd(
    request: Request,
    match_in: JDMatchRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Run the LangGraph evaluation and validation workflow against one job description."""
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    if not match_in.job_description.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Job description must not be empty.",
        )

    jd_raw_key = (
        f"{resume.id}||{json.dumps(resume.parsed_data or {}, sort_keys=True)}||"
        f"{match_in.job_description.strip()}"
    )
    jd_cache_key = hashlib.sha256(jd_raw_key.encode("utf-8")).hexdigest()
    cached = _jd_cache.get(jd_cache_key)
    if cached is not None:
        return JDMatchResponse.model_validate(cached)

    _enforce_daily_ai_budget(resume.user_id or 0)

    agent_output = await app_graph.ainvoke(
        {"parsed_json": resume.parsed_data or {}, "job_description": match_in.job_description}
    )
    if agent_output.get("evaluation_failed", False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Job compatibility evaluation is temporarily unavailable.",
        )

    result = JDMatchResponse(
        match_score=agent_output.get("match_score", 0.0),
        evaluation_reasoning=agent_output.get("evaluation_reasoning", ""),
    )
    if not settings.MOCK_AI:
        _jd_cache.put(jd_cache_key, result.model_dump())
    return result


@router.post("/{resume_id}/match-jds", response_model=BatchJDMatchResponse)
async def match_resume_to_jds_batch(
    request: Request,
    match_in: BatchJDMatchRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Evaluate up to 5 job descriptions against the candidate's resume in 1 LLM call."""
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    cleaned_jds = [jd.strip() for jd in match_in.job_descriptions if jd and jd.strip()]
    if not cleaned_jds:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one non-empty job description is required.",
        )

    candidate_summary = _build_candidate_summary(resume.parsed_data or {})
    if candidate_summary == "No profile evidence available.":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Candidate profile contains no evaluable evidence.",
        )

    batch_jd_raw_key = (
        f"{resume.id}||{json.dumps(resume.parsed_data or {}, sort_keys=True)}||"
        + "||".join(cleaned_jds)
    )
    batch_jd_cache_key = hashlib.sha256(batch_jd_raw_key.encode("utf-8")).hexdigest()
    cached_batch_jd = _batch_jd_cache.get(batch_jd_cache_key)
    if cached_batch_jd is not None:
        return BatchJDMatchResponse.model_validate(cached_batch_jd)

    _enforce_daily_ai_budget(resume.user_id or 0)

    try:
        llm = get_llm_provider()
        system_prompt = batch_evaluator_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
        prompt = batch_evaluator_user_prompt(
            job_descriptions=cleaned_jds,
            candidate_summary=candidate_summary,
        )
        raw = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            response_schema=BATCH_EVALUATOR_SCHEMA,
            temperature=0.0,
        )
        results = parse_batch_jd_results(raw, cleaned_jds)
        response_model = BatchJDMatchResponse(results=results)
        if not settings.MOCK_AI:
            _batch_jd_cache.put(batch_jd_cache_key, response_model.model_dump())
        return response_model
    except HTTPException:
        raise
    except Exception:
        logger.exception("Batch JD match failed for resume %s", resume.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Batch job compatibility evaluation is temporarily unavailable.",
        )


@router.post("/{resume_id}/optimize-bullet", response_model=BulletOptimizationResponse)
async def optimize_bullet_point(
    request: Request,
    req: BulletOptimizationRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Generate 3 STAR-formatted variations for an input resume bullet point."""
    return await _run_bullet_optimizer(request, req, resume.user_id or 0)


@router.post("/{resume_id}/optimize-bullets", response_model=BatchBulletOptimizationResponse)
async def optimize_bullets_batch(
    request: Request,
    req: BatchBulletOptimizationRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Generate 3 STAR-formatted variations for up to 10 resume bullets in 1 LLM call."""
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    cleaned_bullets = [b.strip() for b in req.bullet_points if b and b.strip()]
    if not cleaned_bullets:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one non-empty bullet point is required.",
        )

    batch_bullet_raw_key = (
        f"{(req.target_job_description or '').strip()}||" + "||".join(cleaned_bullets)
    )
    batch_bullet_cache_key = hashlib.sha256(batch_bullet_raw_key.encode("utf-8")).hexdigest()
    cached_batch_bullets = _batch_bullet_cache.get(batch_bullet_cache_key)
    if cached_batch_bullets is not None:
        return BatchBulletOptimizationResponse.model_validate(cached_batch_bullets)

    _enforce_daily_ai_budget(resume.user_id or 0)

    response_json_str = ""
    try:
        llm = get_llm_provider()
        system_prompt = batch_bullet_optimizer_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
        prompt = batch_bullet_optimizer_user_prompt(
            bullet_points=cleaned_bullets,
            target_job_description=req.target_job_description,
        )
        response_json_str = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            response_schema=BATCH_BULLET_OPTIMIZATION_SCHEMA,
        )
        results = parse_batch_bullet_results(response_json_str, cleaned_bullets)
        response_model = BatchBulletOptimizationResponse(results=results)
        if not settings.MOCK_AI:
            _batch_bullet_cache.put(batch_bullet_cache_key, response_model.model_dump())
        return response_model
    except HTTPException:
        raise
    except Exception:
        logger.exception(
            "Failed to batch-optimize bullet points (len=%d, preview=%r)",
            len(response_json_str),
            response_json_str[:250],
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to generate batch bullet point variations. Try fewer bullets or retry shortly.",
        )
