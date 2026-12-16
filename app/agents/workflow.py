import logging
from typing import Any, Dict

from langgraph.graph import StateGraph, END
from pydantic import BaseModel, Field, ValidationError

from app.agents.state import AgentState
from app.core.ai.prompts import (
    EVALUATOR_SCHEMA,
    evaluator_system_prompt,
    evaluator_user_prompt,
    UNTRUSTED_DATA_WARNING,
)
from app.core.ai.utils import extract_json

logger = logging.getLogger(__name__)

_MAX_EVALUATION_ATTEMPTS = 2


class _EvaluationResult(BaseModel):
    score: float = Field(allow_inf_nan=False)
    reasoning: str = Field(min_length=1)


async def prepare_evidence_node(state: AgentState) -> Dict[str, Any]:
    """Build the bounded candidate evidence consumed by the evaluator."""
    job_description = state.get("job_description", "").strip()
    candidate_summary = _build_candidate_summary(state.get("parsed_json", {}))
    errors = []
    if not job_description:
        errors.append("Job description is missing")
    if candidate_summary == "No profile evidence available.":
        errors.append("Candidate profile contains no evaluable evidence")

    return {
        "candidate_summary": candidate_summary,
        "validation_errors": errors,
        "evaluation_failed": bool(errors),
    }


async def suitability_evaluator_node(state: AgentState) -> Dict[str, Any]:
    """Ask the configured model for one evidence-based compatibility result."""
    attempt_count = state.get("attempt_count", 0) + 1
    try:
        from app.core.ai.factory import get_llm_provider
        llm = get_llm_provider()

        system_prompt = evaluator_system_prompt() + f"\n\n{UNTRUSTED_DATA_WARNING}"
        prompt = evaluator_user_prompt(
            job_description=state["job_description"],
            candidate_summary=state["candidate_summary"],
        )
        raw = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            response_schema=EVALUATOR_SCHEMA,
            temperature=0.0,
        )
        return {
            "raw_evaluation": raw,
            "attempt_count": attempt_count,
            "validation_errors": [],
            "retryable_error": True,
            "evaluation_failed": False,
        }
    except Exception as error:
        logger.warning("LLM job-match scoring failed", exc_info=True)
        return {
            "raw_evaluation": "",
            "attempt_count": attempt_count,
            "validation_errors": [f"Evaluation provider failed: {type(error).__name__}"],
            "retryable_error": False,
            "evaluation_failed": True,
        }


async def validate_evaluation_node(state: AgentState) -> Dict[str, Any]:
    """Validate model output and mark malformed responses for one bounded retry."""
    if state.get("evaluation_failed") and not state.get("retryable_error"):
        return {}
    try:
        result = _EvaluationResult.model_validate(extract_json(state.get("raw_evaluation", "")))
        reasoning = result.reasoning.strip()
        if not reasoning:
            raise ValueError("Evaluation reasoning must not be blank")
    except (ValueError, TypeError, ValidationError) as error:
        return {
            "match_score": 0.0,
            "evaluation_reasoning": "",
            "validation_errors": [f"Invalid structured evaluation: {error}"],
            "retryable_error": True,
            "evaluation_failed": True,
        }

    return {
        "match_score": max(0.0, min(100.0, result.score)),
        "evaluation_reasoning": reasoning,
        "validation_errors": [],
        "retryable_error": False,
        "evaluation_failed": False,
    }


def build_candidate_summary(parsed: Dict[str, Any]) -> str:
    """Build a text summary from the parsed resume JSON for LLM evaluation."""
    parts = []
    if parsed.get("name"):
        parts.append(f"Name: {parsed['name']}")

    skills = parsed.get("skills", {})
    if isinstance(skills, dict):
        hard = [str(s) for s in (skills.get("hard_skills") or []) if s]
        soft = [str(s) for s in (skills.get("soft_skills") or []) if s]
        if hard:
            parts.append(f"Technical Skills: {', '.join(hard)}")
        if soft:
            parts.append(f"Soft Skills: {', '.join(soft)}")

    for exp in parsed.get("experience") or []:
        if not isinstance(exp, dict):
            continue
        title = exp.get("job_title") or exp.get("position", "")
        company = exp.get("company", "")
        start = exp.get("start_date") or ""
        end = exp.get("end_date") or ""
        date_span = f" ({start} to {end})" if (start or end) else ""
        desc = exp.get("description", "")
        parts.append(f"Experience: {title} at {company}{date_span} — {desc}")

    for edu in parsed.get("education") or []:
        if not isinstance(edu, dict):
            continue
        degree = edu.get("degree") or ""
        major = edu.get("major") or ""
        institution = edu.get("institution") or ""
        year = edu.get("graduation_year")
        degree_str = f"{degree} in {major}".strip() if major else degree
        year_str = f" ({year})" if year else ""
        parts.append(f"Education: {degree_str} from {institution}{year_str}")

    return "\n".join(parts) if parts else "No profile evidence available."


_build_candidate_summary = build_candidate_summary


def route_after_evidence(state: AgentState) -> str:
    return END if state.get("evaluation_failed", False) else "evaluate"


def route_after_validation(state: AgentState) -> str:
    if (
        state.get("evaluation_failed", False)
        and state.get("retryable_error", False)
        and state.get("attempt_count", 0) < _MAX_EVALUATION_ATTEMPTS
    ):
        return "retry"
    return END


# Assemble the Graph Flow
workflow = StateGraph(AgentState)

# Register nodes
workflow.add_node("prepare_evidence", prepare_evidence_node)
workflow.add_node("evaluator", suitability_evaluator_node)
workflow.add_node("validate_evaluation", validate_evaluation_node)

# Set entry boundary
workflow.set_entry_point("prepare_evidence")

# Configure conditional edges
workflow.add_conditional_edges(
    "prepare_evidence",
    route_after_evidence,
    {
        "evaluate": "evaluator",
        END: END,
    }
)

workflow.add_edge("evaluator", "validate_evaluation")

workflow.add_conditional_edges(
    "validate_evaluation",
    route_after_validation,
    {
        "retry": "evaluator",
        END: END,
    },
)

# Compile
app_graph = workflow.compile()
