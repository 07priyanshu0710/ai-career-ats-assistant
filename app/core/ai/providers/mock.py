import json
import re
from typing import Any

from app.core.ai.base import LLMProvider

# Deterministic canned responses for MOCK_AI mode. Keeping them in one place
# means the rest of the app has a single, thin code path: get_llm_provider()
# returns this provider and no other module needs a MOCK_AI branch.

_JANE_DOE_PROFILE = {
    "name": "Jane Doe (Mocked)",
    "contact": {
        "email": "jane.doe@example.com",
        "phone": "123-456-7890",
        "location": "San Francisco, CA",
        "linkedin": "linkedin.com/in/janedoe"
    },
    "education": [
        {
            "institution": "Stanford University",
            "degree": "B.S. Computer Science",
            "major": "Computer Science",
            "graduation_year": 2022
        }
    ],
    "experience": [
        {
            "company": "Tech Corp",
            "job_title": "Software Engineer",
            "start_date": "2022",
            "end_date": "Present",
            "description": "Built scalable backend services using FastAPI and PostgreSQL."
        }
    ],
    "skills": {
        "hard_skills": ["Python", "FastAPI", "SQL", "Docker"],
        "soft_skills": ["Leadership", "Communication", "Problem Solving"]
    }
}

_ATS_MOCK = {
    "score": 85.0,
    "formatting_feedback": "The layout is clean and uses a standard single-column format. Font hierarchy is good.",
    "skills_feedback": "Great technical skills section. Python and FastAPI are prominently highlighted.",
    "completeness_feedback": "All core sections (contact, education, experience) are present and complete.",
    "suggestions": [
        "Add specific metrics/percentages to your job descriptions to highlight impact.",
        "Include a link to your GitHub profile if available."
    ]
}

_EVALUATOR_MOCK = {
    "score": 75.0,
    "reasoning": "Mock evaluation (MOCK_AI mode): a live LLM is not invoked, so the score is a fixed stand-in.",
    "matched_skills": ["Python", "FastAPI"],
    "missing_keywords": [],
}

_BULLET_VARIATIONS = [
    {
        "type": "Metric & Impact Focused",
        "rewritten_bullet": "Engineered high-performance services, improving response throughput by [X%].",
        "improvement_explanation": "Uses an explicit placeholder for a metric the candidate must verify."
    },
    {
        "type": "STAR Method (Action Oriented)",
        "rewritten_bullet": "Architected and deployed production backend infrastructure, supporting [N] active requests.",
        "improvement_explanation": "Highlights architectural ownership without fabricating operational scale."
    },
    {
        "type": "Target Job Keywords Aligned",
        "rewritten_bullet": "Optimized async API workflows to maximize throughput and system stability.",
        "improvement_explanation": "Integrates high-value target role keywords."
    }
]

_BULLET_TAG_RE = re.compile(r"<original_bullet_point>\n(.*?)\n</original_bullet_point>", re.S)
_BULLET_LIST_TAG_RE = re.compile(r"<original_bullet_points>\n(.*?)\n</original_bullet_points>", re.S)
_JD_LIST_TAG_RE = re.compile(r"<job_descriptions>\n(.*?)\n</job_descriptions>", re.S)


def _extract_original_bullet(prompt: str) -> str:
    match = _BULLET_TAG_RE.search(prompt)
    return match.group(1).strip() if match else "Provided by the caller"


def _extract_batch_bullets(prompt: str) -> list[str]:
    match = _BULLET_LIST_TAG_RE.search(prompt)
    if not match:
        return ["Provided by the caller"]
    lines = []
    for line in match.group(1).splitlines():
        cleaned = re.sub(r"^\[\d+\]\s*", "", line).strip()
        if cleaned:
            lines.append(cleaned)
    return lines or ["Provided by the caller"]


def _extract_batch_jd_count(prompt: str) -> int:
    match = _JD_LIST_TAG_RE.search(prompt)
    if not match:
        return 1
    markers = re.findall(r"^\[JD\s+(\d+)\]", match.group(1), re.M)
    return max(1, len(markers))


class MockProvider(LLMProvider):
    """
    Offline stand-in for LLM providers used when settings.MOCK_AI is enabled.

    Returns a canned JSON object matching whichever response_schema was
    requested, so mock mode exercises the same parsing/validation code paths
    as a real provider without network calls or spend.
    """

    async def generate(
        self,
        prompt: str,
        system_prompt: str = None,
        temperature: float = 0.0,
        response_schema: Any = None,
        **kwargs: Any
    ) -> str:
        payload = self._mock_payload(prompt, response_schema)
        if payload is None:
            return (
                "Mock response: I analyzed the provided context. In MOCK_AI mode "
                "the live model is not invoked."
            )
        return json.dumps(payload)

    def _mock_payload(self, prompt: str, response_schema: Any) -> Any | None:
        if not isinstance(response_schema, dict):
            return None
        props = response_schema.get("properties", {})
        if "profile" in props and "ats_feedback" in props:
            return {
                "profile": _JANE_DOE_PROFILE,
                "ats_feedback": _ATS_MOCK,
            }
        if "results" in props:
            item_props = (
                props.get("results", {}).get("items", {}).get("properties", {})
            )
            if "optimized_variations" in item_props:
                bullets = _extract_batch_bullets(prompt)
                return {
                    "results": [
                        {
                            "index": idx,
                            "original_bullet": bullet,
                            "optimized_variations": _BULLET_VARIATIONS,
                        }
                        for idx, bullet in enumerate(bullets)
                    ]
                }
            if "score" in item_props and "reasoning" in item_props:
                count = _extract_batch_jd_count(prompt)
                return {
                    "results": [
                        {
                            "index": idx,
                            "score": _EVALUATOR_MOCK["score"],
                            "reasoning": _EVALUATOR_MOCK["reasoning"],
                            "matched_skills": _EVALUATOR_MOCK["matched_skills"],
                            "missing_keywords": _EVALUATOR_MOCK["missing_keywords"],
                        }
                        for idx in range(count)
                    ]
                }
        if "score" in props and "reasoning" in props:
            return _EVALUATOR_MOCK
        if "formatting_feedback" in props:
            return _ATS_MOCK
        if "optimized_variations" in props:
            return {
                "original_bullet": _extract_original_bullet(prompt),
                "optimized_variations": _BULLET_VARIATIONS,
            }
        if "cover_letter" in props:
            return {
                "cover_letter": (
                    "Dear Hiring Team,\n\n"
                    "With hands-on experience in Python, FastAPI, and PostgreSQL, I am excited to apply for this role "
                    "(MOCK_AI mode response)."
                )
            }
        if "questions" in props:
            return {
                "questions": [
                    {
                        "question": "Walk me through a FastAPI backend you scaled.",
                        "category": "Technical",
                        "focus_skill": "FastAPI",
                        "star_outline": "Situation: Backend service. Task: Improve API latency. Action: Tuned SQL queries. Result: Measurable speed-up (MOCK_AI mode).",
                    }
                ]
            }
        if "contact" in props or "education" in props:
            return _JANE_DOE_PROFILE
        return None
