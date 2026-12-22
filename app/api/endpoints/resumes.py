import hashlib
import json
import logging
import os
import re
from typing import Any, Dict, List

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm.attributes import flag_modified

from app.agents.workflow import app_graph, build_candidate_summary
from app.api.deps import get_current_user, get_owned_resume
from app.core.ai.factory import get_llm_provider
from app.core.ai.prompts import (
    BATCH_BULLET_OPTIMIZATION_SCHEMA,
    BATCH_EVALUATOR_SCHEMA,
    BULLET_OPTIMIZATION_SCHEMA,
    COMBINED_UPLOAD_ATS_SCHEMA,
    COVER_LETTER_SCHEMA,
    INTERVIEW_PREP_SCHEMA,
    MAX_PROMPT_RAW_TEXT_CHARS,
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
    cover_letter_system_prompt,
    cover_letter_user_prompt,
    interview_prep_system_prompt,
    interview_prep_user_prompt,
    resume_extraction_system_prompt,
    resume_extraction_user_prompt,
)
from app.core.ai.utils import extract_json
from app.core.cache import LRUCache
from app.core.config import settings
from app.core.rate_limit import (
    DailyQuotaLimiter,
    RateLimiter,
    reject_if_limited,
)
from app.db.session import get_db
from app.models.jd_evaluation import JDEvaluation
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
    CoverLetterRequest,
    CoverLetterResponse,
    DocxExportRequest,
    InterviewPrepRequest,
    InterviewPrepResponse,
    JDMatchHistoryItem,
    JDMatchRequest,
    JDMatchResponse,
    ResumeDetail,
    ResumeProfileUpdate,
    ResumeSummary,
)
from app.services.ats import ATSGenerationError, ATSService
from app.services.chunker import chunk_text
from app.services.docx_export import build_ats_resume_docx
from app.services.embeddings import EmbeddingsService
from app.services.parsers.factory import ParserFactory
from app.services.rag import RAGRetrievalError, RAGService, clear_rag_cache, get_cached_rag_answer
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

_endpoint_cache: LRUCache[Dict[str, Any]] = LRUCache(256)


def _cache_key(prefix: str, raw: str) -> str:
    return f"{prefix}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def _resume_metadata(parsed_data: Dict[str, Any], filename: str) -> Dict[str, str]:
    name = parsed_data.get("name") or "Unknown"
    email = (parsed_data.get("contact") or {}).get("email") or ""
    return {"name": name, "candidate_name": name, "email": email, "filename": filename}


def clear_endpoint_caches() -> None:
    _endpoint_cache.clear()


def _check_daily_ai_budget(user_id: int) -> None:
    """Verify optional in-memory UTC-day global and per-user AI call budgets."""
    if settings.MOCK_AI:
        return
    checks = [
        ("global", settings.AI_DAILY_GLOBAL_LIMIT, "Daily AI service budget reached. Please try again tomorrow."),
        (f"user:{user_id}", settings.AI_DAILY_USER_LIMIT, "Your daily AI request limit has been reached. Please try again tomorrow."),
    ]
    for key, limit, detail in checks:
        if daily_ai_quota.would_exceed(key, limit):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=detail,
            )


def _consume_daily_ai_budget(user_id: int) -> None:
    """Record 1 successful AI call against in-memory global and per-user UTC-day budgets."""
    if settings.MOCK_AI:
        return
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
        .order_by(Resume.created_at.desc(), Resume.id.desc())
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
        raw_text, raw_layout = await anyio.to_thread.run_sync(parser.parse, file_bytes)
        layout_diagnostics = raw_layout if isinstance(raw_layout, dict) else {}
    except Exception:
        logger.warning("Failed to parse uploaded resume %s", filename, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Failed to parse text from the uploaded file. Ensure it is a valid, uncorrupted PDF or DOCX.",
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

    _check_daily_ai_budget(current_user.id)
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
        parsed_data, ats_feedback = parse_upload_ai_output(
            json_output_str,
            current_user.email,
            raw_text=raw_text,
            layout_diagnostics=layout_diagnostics,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to parse structured resume data")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Resume analysis is temporarily unavailable. Please try again later.",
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
    indexed = False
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

        metadata = _resume_metadata(parsed_data, filename)
        embeddings_service = EmbeddingsService()
        vectors = await embeddings_service.generate_embeddings_batch(text_chunks)
        await vector_db.upsert_chunks(
            chunks=list(zip(text_chunks, vectors)),
            resume_id=resume.id,
            metadata=metadata,
        )
        indexed = True

        await db.commit()
        commit_completed = True
    except HTTPException:
        await db.rollback()
        raise
    except Exception as e:
        await db.rollback()
        logger.error("Failed to %s resume %s: %s", "finalize" if indexed else "index", resume.id, e)
        if not commit_completed:
            try:
                await vector_db.delete_resume_points(resume_id=resume.id)
            except Exception as cleanup_error:
                logger.warning("Failed to clean up Qdrant points for resume %s: %s", resume.id, cleanup_error)
        raise HTTPException(
            status_code=(
                status.HTTP_500_INTERNAL_SERVER_ERROR
                if indexed
                else status.HTTP_503_SERVICE_UNAVAILABLE
            ),
            detail=(
                "Failed to index resume. Please try again later."
                if indexed
                else "Resume indexing is temporarily unavailable. Please try again later."
            ),
        )

    _consume_daily_ai_budget(current_user.id)

    return {
        "id": resume.id,
        "filename": filename,
        "parsed_profile": parsed_data,
        "ats_feedback": ats_feedback,
        "has_ats_feedback": ats_feedback is not None,
        "text_truncated": len(raw_text) > MAX_PROMPT_RAW_TEXT_CHARS,
    }


def _to_resume_detail(resume: Resume) -> ResumeDetail:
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
        text_truncated=len(resume.raw_text or "") > MAX_PROMPT_RAW_TEXT_CHARS,
        created_at=resume.created_at,
    )


@router.get("/{resume_id}", response_model=ResumeDetail)
async def get_resume(
    resume: Resume = Depends(get_owned_resume),
):
    """Fetch one of the authenticated candidate's resumes."""
    return _to_resume_detail(resume)


@router.patch("/{resume_id}", response_model=ResumeDetail)
async def update_resume_profile(
    request: Request,
    payload: ResumeProfileUpdate,
    resume: Resume = Depends(get_owned_resume),
    db: AsyncSession = Depends(get_db),
):
    """Update an owned resume's structured profile and re-index Qdrant vectors."""
    reject_if_limited(llm_limiter, request, "Too many requests from this client. Try again later.")
    parsed_data = payload.parsed_profile.model_dump()
    if not parsed_data.get("name") or str(parsed_data.get("name")).lower() in ("unknown", "null", "none"):
        parsed_data["name"] = "Candidate"

    if resume.parsed_data != parsed_data:
        resume.ats_feedback = None
        # Write the invalidation even if separate ATS evaluation is still in flight.
        flag_modified(resume, "ats_feedback")
    resume.parsed_data = parsed_data
    summary_text = build_candidate_summary(parsed_data)
    raw_text = (resume.raw_text or "").strip()
    index_text = f"{summary_text}\n\n{raw_text}" if raw_text else summary_text
    text_chunks = (
        chunk_text(
            index_text,
            chunk_size=settings.EMBEDDING_CHUNK_SIZE,
            chunk_overlap=settings.EMBEDDING_CHUNK_OVERLAP,
        )
        or [index_text]
    )[:settings.MAX_EMBEDDING_CHUNKS]

    metadata = _resume_metadata(parsed_data, resume.filename or "")

    new_ids: List[str] = []
    committed = False
    vector_db = VectorDBService()
    try:
        vectors = await EmbeddingsService().generate_embeddings_batch(text_chunks)
        new_ids = await vector_db.upsert_chunks(
            chunks=list(zip(text_chunks, vectors)),
            resume_id=resume.id,
            metadata=metadata,
        ) or []
        await db.commit()
        committed = True
    except Exception:
        await db.rollback()
        if new_ids and not committed:
            try:
                await vector_db.client.delete(
                    collection_name="resumes",
                    points_selector=new_ids,
                )
            except Exception as rollback_vdb_err:
                logger.warning("Failed to roll back new vectors for resume %s: %s", resume.id, rollback_vdb_err)
        logger.exception("Failed to update and re-index resume %s", resume.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile update is temporarily unavailable. Please try again later.",
        )

    try:
        await vector_db.delete_resume_points(
            resume_id=resume.id,
            exclude_ids=set(new_ids),
        )
    except Exception as cleanup_err:
        logger.warning("Failed to remove superseded vectors for resume %s: %s", resume.id, cleanup_err)

    clear_rag_cache()
    return _to_resume_detail(resume)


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
    clear_rag_cache()
    return None


async def _execute_rag_chat(
    request: Request,
    chat_in: ChatRequest,
    resume: Resume,
) -> str:
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")
    if not chat_in.query.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query must not be empty.",
        )

    history_dicts = [t.model_dump() for t in chat_in.history]
    was_cached = get_cached_rag_answer(resume.id, chat_in.query, history=history_dicts) is not None
    if not was_cached:
        _check_daily_ai_budget(resume.user_id or 0)

    try:
        answer = await RAGService().answer_candidate_query(
            query=chat_in.query,
            resume_id=resume.id,
            raw_text=resume.raw_text,
            history=history_dicts,
            candidate_summary=build_candidate_summary(resume.parsed_data or {}),
        )
    except RAGRetrievalError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Resume search is temporarily unavailable. Please try again later.",
        )

    if not was_cached and answer != "I could not generate an answer right now. Please try again later.":
        _consume_daily_ai_budget(resume.user_id or 0)
    return answer


@router.post("/{resume_id}/chat", response_model=ChatResponse)
async def chat_with_resume(
    request: Request,
    chat_in: ChatRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Query specific details of a resume using the RAG Service."""
    answer = await _execute_rag_chat(request, chat_in, resume)
    return ChatResponse(answer=answer)


@router.post("/{resume_id}/ats-feedback", response_model=ATSFeedbackResponse)
async def get_resume_ats_feedback(
    request: Request,
    force: bool = Query(default=False, description="Force fresh ATS evaluation instead of returning cached feedback"),
    resume: Resume = Depends(get_owned_resume),
    db: AsyncSession = Depends(get_db),
):
    """
    Get detailed ATS optimization feedback and score for a candidate's resume.
    Returns persisted feedback from PostgreSQL when available (0 LLM calls) unless force=true.
    """
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    if not force and isinstance(resume.ats_feedback, dict):
        try:
            return ATSFeedbackResponse.model_validate(resume.ats_feedback)
        except ValidationError:
            pass

    resume_id = resume.id
    parsed_data = resume.parsed_data
    user_id = resume.user_id or 0
    ran_evaluation = False

    def check_evaluation_budget() -> None:
        nonlocal ran_evaluation
        _check_daily_ai_budget(user_id)
        ran_evaluation = True

    existing_layout_warnings = (
        [
            w for w in (resume.ats_feedback.get("parsability_warnings") or [])
            if isinstance(w, str) and ("PDF" in w or "DOCX" in w or "extractable text" in w)
        ]
        if force and isinstance(resume.ats_feedback, dict)
        else []
    )

    ats_service = ATSService()
    try:
        feedback = await ats_service.generate_ats_feedback(
            parsed_data=parsed_data or {},
            raw_text=resume.raw_text or "",
            force=force,
            before_evaluation=check_evaluation_budget,
        )
    except ATSGenerationError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ATS feedback is temporarily unavailable.",
        )

    if existing_layout_warnings:
        merged_warnings = list(dict.fromkeys([*(feedback.get("parsability_warnings") or []), *existing_layout_warnings]))
        feedback = {**feedback, "parsability_warnings": merged_warnings}

    if not settings.MOCK_AI:
        try:
            # Do not restore stale feedback if a profile edit committed during evaluation.
            current = await db.get(Resume, resume_id, populate_existing=True, with_for_update=True)
            if current is not None and current.parsed_data == parsed_data:
                current.ats_feedback = feedback
            await db.commit()
        except Exception:
            await db.rollback()
            logger.warning("Failed to persist ATS feedback for resume %s", resume_id)

    if ran_evaluation:
        _consume_daily_ai_budget(user_id)
    return feedback


@router.post("/{resume_id}/match-jd", response_model=JDMatchResponse)
async def match_resume_to_jd(
    request: Request,
    match_in: JDMatchRequest,
    current_user: User = Depends(get_current_user),
    resume: Resume = Depends(get_owned_resume),
    db: AsyncSession = Depends(get_db),
):
    """Run the LangGraph evaluation and validation workflow against one job description."""
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    if not match_in.job_description.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Job description must not be empty.",
        )

    jd_cache_key = _cache_key(
        "jd",
        f"{resume.id}||{json.dumps(resume.parsed_data or {}, sort_keys=True)}||"
        f"{match_in.job_description.strip()}",
    )
    cached = _endpoint_cache.get(jd_cache_key)
    resume_id = resume.id
    user_id = resume.user_id or 0
    if cached is not None:
        result = JDMatchResponse.model_validate(cached)
    else:
        _check_daily_ai_budget(user_id)

        agent_output = await app_graph.ainvoke(
            {
                "parsed_json": resume.parsed_data or {},
                "job_description": match_in.job_description,
                "raw_text": resume.raw_text or "",
            }
        )
        if agent_output.get("evaluation_failed", False):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Job compatibility evaluation is temporarily unavailable.",
            )

        result = JDMatchResponse(
            match_score=agent_output.get("match_score", 0.0),
            evaluation_reasoning=agent_output.get("evaluation_reasoning", ""),
            deterministic_score=agent_output.get("deterministic_score"),
            matched_skills=agent_output.get("matched_skills", []),
            missing_keywords=agent_output.get("missing_keywords", []),
        )
        if not settings.MOCK_AI:
            _endpoint_cache.put(jd_cache_key, result.model_dump())

    try:
        jd_clean = match_in.job_description.strip()
        preview = jd_clean[:100] + ("..." if len(jd_clean) > 100 else "")
        db.add(
            JDEvaluation(
                resume_id=resume_id,
                user_id=current_user.id,
                jd_hash=hashlib.sha256(jd_clean.encode("utf-8")).hexdigest(),
                job_description_preview=preview,
                job_description=jd_clean,
                match_score=result.match_score,
                deterministic_score=result.deterministic_score,
                evaluation_reasoning=result.evaluation_reasoning,
                matched_skills=result.matched_skills,
                missing_keywords=result.missing_keywords,
            )
        )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.warning("Failed to persist JD match history for resume %s", resume_id)

    if cached is None:
        _consume_daily_ai_budget(user_id)
    return result


@router.get("/{resume_id}/match-history", response_model=List[JDMatchHistoryItem])
async def list_jd_match_history(
    limit: int = Query(default=20, ge=1, le=50),
    resume: Resume = Depends(get_owned_resume),
    db: AsyncSession = Depends(get_db),
):
    """List saved JD compatibility evaluations for an owned resume."""
    result = await db.execute(
        select(JDEvaluation)
        .where(JDEvaluation.resume_id == resume.id)
        .order_by(JDEvaluation.created_at.desc(), JDEvaluation.id.desc())
        .limit(limit)
    )
    return result.scalars().all()


@router.delete("/{resume_id}/match-history/{evaluation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_jd_match_history_item(
    evaluation_id: int,
    resume: Resume = Depends(get_owned_resume),
    db: AsyncSession = Depends(get_db),
):
    """Delete one saved JD compatibility evaluation for an owned resume."""
    row = await db.get(JDEvaluation, evaluation_id)
    if row is None or row.resume_id != resume.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evaluation record not found.",
        )
    await db.delete(row)
    await db.commit()
    return None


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

    candidate_summary = build_candidate_summary(resume.parsed_data or {})
    if candidate_summary == "No profile evidence available.":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Candidate profile contains no evaluable evidence.",
        )

    batch_jd_cache_key = _cache_key(
        "batch_jd",
        f"{resume.id}||{json.dumps(resume.parsed_data or {}, sort_keys=True)}||" + "||".join(cleaned_jds),
    )
    cached_batch_jd = _endpoint_cache.get(batch_jd_cache_key)
    if cached_batch_jd is not None:
        return BatchJDMatchResponse.model_validate(cached_batch_jd)

    _check_daily_ai_budget(resume.user_id or 0)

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
        results = parse_batch_jd_results(
            raw,
            cleaned_jds,
            parsed_data=resume.parsed_data or {},
            raw_text=resume.raw_text or "",
        )
        response_model = BatchJDMatchResponse(results=results)
        if not settings.MOCK_AI:
            _endpoint_cache.put(batch_jd_cache_key, response_model.model_dump())
        _consume_daily_ai_budget(resume.user_id or 0)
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
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")

    if not req.bullet_point or not req.bullet_point.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bullet point text must not be empty.",
        )

    cache_key = _cache_key(
        "bullet",
        f"{req.bullet_point.strip()}||{(req.target_job_description or '').strip()}",
    )
    cached = _endpoint_cache.get(cache_key)
    if cached is not None:
        return BulletOptimizationResponse.model_validate(cached)

    user_id = resume.user_id or 0
    _check_daily_ai_budget(user_id)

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
            _endpoint_cache.put(cache_key, result.model_dump())
        _consume_daily_ai_budget(user_id)
        return result
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to optimize bullet point")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to generate bullet point variations. Please try again later.",
        )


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

    batch_bullet_cache_key = _cache_key(
        "batch_bullet",
        f"{(req.target_job_description or '').strip()}||" + "||".join(cleaned_bullets),
    )
    cached_batch_bullets = _endpoint_cache.get(batch_bullet_cache_key)
    if cached_batch_bullets is not None:
        return BatchBulletOptimizationResponse.model_validate(cached_batch_bullets)

    _check_daily_ai_budget(resume.user_id or 0)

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
            _endpoint_cache.put(batch_bullet_cache_key, response_model.model_dump())
        _consume_daily_ai_budget(resume.user_id or 0)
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


@router.post("/{resume_id}/export-docx")
async def export_tailored_docx(
    req: DocxExportRequest | None = None,
    resume: Resume = Depends(get_owned_resume),
):
    """Export an ATS-safe single-column DOCX from the candidate profile and optional tailored bullets."""
    replacements = [item.model_dump() for item in (req.tailored_bullets if req else [])]
    docx_bytes = build_ats_resume_docx(resume.parsed_data or {}, tailored_bullets=replacements)
    raw_stem = os.path.splitext(os.path.basename(resume.filename or "resume"))[0]
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_stem).strip("-.") or "resume"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_stem}-tailored.docx"'},
    )


async def _run_jd_generation(
    request: Request,
    resume: Resume,
    job_description: str,
    cache_prefix: str,
    cache_raw: str,
    prompt_builder,
    system_prompt: str,
    schema: Dict[str, Any],
    response_model_cls,
    has_content,
    error_detail: str,
):
    reject_if_limited(llm_limiter, request, "Too many AI requests from this client. Try again later.")
    if not job_description.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Job description must not be empty.")

    candidate_summary = build_candidate_summary(resume.parsed_data or {})
    if candidate_summary == "No profile evidence available.":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Candidate profile contains no evaluable evidence.")

    cache_key = _cache_key(cache_prefix, cache_raw)
    cached = _endpoint_cache.get(cache_key)
    if cached is not None:
        cached_result = response_model_cls.model_validate(cached)
        if has_content(cached_result):
            return cached_result

    _check_daily_ai_budget(resume.user_id or 0)
    try:
        llm = get_llm_provider()
        raw = await llm.generate(
            prompt=prompt_builder(candidate_summary),
            system_prompt=system_prompt + f"\n\n{UNTRUSTED_DATA_WARNING}",
            response_schema=schema,
        )
        result = response_model_cls.model_validate(extract_json(raw))
        if not has_content(result):
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=error_detail)
        if not settings.MOCK_AI:
            _endpoint_cache.put(cache_key, result.model_dump())
        _consume_daily_ai_budget(resume.user_id or 0)
        return result
    except HTTPException:
        raise
    except Exception:
        logger.exception("JD generation failed for resume %s", resume.id)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=error_detail)


@router.post("/{resume_id}/cover-letter", response_model=CoverLetterResponse)
async def generate_cover_letter(
    request: Request,
    req: CoverLetterRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Generate a tailored, resume-grounded cover letter for a target job description."""
    cache_raw = (
        f"{resume.id}||{json.dumps(resume.parsed_data or {}, sort_keys=True)}||"
        f"{req.company_name or ''}||{req.role_title or ''}||{req.tone}||{req.job_description.strip()}"
    )
    return await _run_jd_generation(
        request=request,
        resume=resume,
        job_description=req.job_description,
        cache_prefix="cover",
        cache_raw=cache_raw,
        prompt_builder=lambda s: cover_letter_user_prompt(
            candidate_summary=s,
            job_description=req.job_description,
            company_name=req.company_name,
            role_title=req.role_title,
            tone=req.tone,
        ),
        system_prompt=cover_letter_system_prompt(),
        schema=COVER_LETTER_SCHEMA,
        response_model_cls=CoverLetterResponse,
        has_content=lambda result: bool(result.cover_letter.strip()),
        error_detail="Cover letter generation is temporarily unavailable.",
    )


@router.post("/{resume_id}/interview-prep", response_model=InterviewPrepResponse)
async def generate_interview_prep(
    request: Request,
    req: InterviewPrepRequest,
    resume: Resume = Depends(get_owned_resume),
):
    """Generate tailored interview questions and STAR talking points grounded in the resume."""
    cache_raw = f"{resume.id}||{json.dumps(resume.parsed_data or {}, sort_keys=True)}||{req.job_description.strip()}"
    return await _run_jd_generation(
        request=request,
        resume=resume,
        job_description=req.job_description,
        cache_prefix="prep",
        cache_raw=cache_raw,
        prompt_builder=lambda s: interview_prep_user_prompt(
            candidate_summary=s,
            job_description=req.job_description,
        ),
        system_prompt=interview_prep_system_prompt(),
        schema=INTERVIEW_PREP_SCHEMA,
        response_model_cls=InterviewPrepResponse,
        has_content=lambda result: bool(result.questions),
        error_detail="Interview preparation generation is temporarily unavailable.",
    )
