from typing import Any, Dict, List, NotRequired, TypedDict


class AgentState(TypedDict):
    parsed_json: Dict[str, Any]
    job_description: str
    candidate_summary: NotRequired[str]
    raw_evaluation: NotRequired[str]
    validation_errors: NotRequired[List[str]]
    match_score: NotRequired[float]
    evaluation_reasoning: NotRequired[str]
    attempt_count: NotRequired[int]
    retryable_error: NotRequired[bool]
    evaluation_failed: NotRequired[bool]
