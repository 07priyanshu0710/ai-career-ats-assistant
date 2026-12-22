"""Deterministic ATS parsability diagnostics and skill/keyword overlap helpers."""

import re
from typing import Any, Dict, List

# Compact alias table mapping common shorthand or variants to canonical lowercase forms.
SKILL_ALIASES: Dict[str, str] = {
    "py": "python",
    "python3": "python",
    "js": "javascript",
    "ts": "typescript",
    "k8s": "kubernetes",
    "pg": "postgresql",
    "postgres": "postgresql",
    "mongo": "mongodb",
    "reactjs": "react",
    "react.js": "react",
    "nextjs": "next.js",
    "nodejs": "node.js",
    "aws": "amazon web services",
    "gcp": "google cloud",
    "ci/cd": "ci/cd",
    "ml": "machine learning",
    "ai": "artificial intelligence",
    "llm": "large language models",
    "llms": "large language models",
    "tf": "terraform",
    "gql": "graphql",
    "rest api": "rest api",
    "restful": "rest api",
}

# Tech terms matched case-sensitively so prose like "let's go fast" is ignored.
_CASE_SENSITIVE_TERMS = ("Go",)

# Common technical skill/keyword lexicon extracted from JDs when structured JD tags aren't provided.
_KNOWN_TECH_TERMS = (
    "python",
    "java",
    "javascript",
    "typescript",
    "golang",
    "rust",
    "c++",
    "c#",
    "sql",
    "postgresql",
    "mysql",
    "mongodb",
    "redis",
    "qdrant",
    "fastapi",
    "django",
    "flask",
    "react",
    "next.js",
    "node.js",
    "vue",
    "angular",
    "tailwind",
    "docker",
    "kubernetes",
    "terraform",
    "ansible",
    "linux",
    "git",
    "github actions",
    "ci/cd",
    "amazon web services",
    "google cloud",
    "azure",
    "oracle cloud",
    "graphql",
    "rest api",
    "microservices",
    "kafka",
    "rabbitmq",
    "celery",
    "sqlalchemy",
    "alembic",
    "pydantic",
    "pytest",
    "langchain",
    "langgraph",
    "rag",
    "machine learning",
    "deep learning",
    "pytorch",
    "tensorflow",
    "scikit-learn",
    "pandas",
    "numpy",
    "spark",
    "airflow",
    "prometheus",
    "grafana",
    "agile",
    "scrum",
)

_METRIC_RE = re.compile(r"\b\d+(?:\.\d+)?%|\$\d+[\d,.]*[kmb]?|\b\d+x\b|\b\d{2,}\+?\s*(?:users|clients|requests|ms|hrs|hours|engineers|services|days)\b", re.I)


def canonicalize_skill(term: str) -> str:
    cleaned = re.sub(r"\s+", " ", (term or "").strip().lower())
    return SKILL_ALIASES.get(cleaned, cleaned)


def merge_keywords(llm_items: List[str], det_items: List[str], limit: int = 12) -> List[str]:
    seen = set()
    merged: List[str] = []
    for item in [*(llm_items or []), *(det_items or [])]:
        clean = str(item or "").strip()
        key = canonicalize_skill(clean)
        if clean and key not in seen:
            seen.add(key)
            merged.append(clean)
        if len(merged) >= limit:
            break
    return merged


def _alias_pattern(alias: str) -> str:
    return r"(?<![a-z0-9.])" + re.escape(alias) + r"(?![a-z0-9])"


def _extract_jd_terms(job_description: str) -> List[str]:
    jd_raw = job_description or ""
    jd_lower = jd_raw.lower()
    if not jd_lower.strip():
        return []

    found: List[str] = []
    seen = set()

    # Check alias keys as whole words/tokens first so "k8s" / "aws" / "postgres" match
    # without matching dotted suffixes like ".js" inside "Node.js".
    for alias, canonical in SKILL_ALIASES.items():
        if re.search(_alias_pattern(alias), jd_lower) and canonical not in seen:
            seen.add(canonical)
            found.append(canonical)

    for term in _KNOWN_TECH_TERMS:
        pattern = r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])"
        if re.search(pattern, jd_lower) and term not in seen:
            seen.add(term)
            found.append(term)

    for term in _CASE_SENSITIVE_TERMS:
        canonical = term.lower()
        pattern = r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])"
        if re.search(pattern, jd_raw) and canonical not in seen:
            seen.add(canonical)
            found.append(canonical)

    return found


def _collect_candidate_evidence(parsed_data: Dict[str, Any], raw_text: str = "") -> tuple[set[str], str, str]:
    skills_obj = parsed_data.get("skills") or {}
    hard = skills_obj.get("hard_skills") or [] if isinstance(skills_obj, dict) else []
    soft = skills_obj.get("soft_skills") or [] if isinstance(skills_obj, dict) else []

    canonical_skills: set[str] = set()
    for s in [*hard, *soft]:
        if isinstance(s, str) and s.strip():
            canonical_skills.add(canonicalize_skill(s))

    for proj in parsed_data.get("projects") or []:
        if isinstance(proj, dict):
            for t in proj.get("technologies") or []:
                if isinstance(t, str) and t.strip():
                    canonical_skills.add(canonicalize_skill(t))

    blob_parts = [
        str(parsed_data.get("summary") or ""),
        " ".join(canonical_skills),
        " ".join(
            f"{exp.get('job_title', '')} {exp.get('description', '')}"
            for exp in (parsed_data.get("experience") or [])
            if isinstance(exp, dict)
        ),
        " ".join(
            f"{proj.get('name', '')} {proj.get('description', '')}"
            for proj in (parsed_data.get("projects") or [])
            if isinstance(proj, dict)
        ),
        raw_text or "",
    ]
    raw_blob = " ".join(blob_parts)
    return canonical_skills, raw_blob.lower(), raw_blob


def compute_jd_overlap(
    parsed_data: Dict[str, Any],
    job_description: str,
    raw_text: str = "",
) -> Dict[str, Any]:
    """Compute deterministic skill/keyword overlap and gap list against a JD."""
    jd_terms = _extract_jd_terms(job_description)
    if not jd_terms:
        return {
            "matched_skills": [],
            "missing_keywords": [],
            "deterministic_score": None,
        }

    canonical_skills, evidence_blob, evidence_raw = _collect_candidate_evidence(parsed_data, raw_text)
    case_sensitive_lower = {t.lower(): t for t in _CASE_SENSITIVE_TERMS}
    matched: List[str] = []
    missing: List[str] = []

    for term in jd_terms:
        in_skills = term in canonical_skills
        if term in case_sensitive_lower:
            in_blob = bool(
                re.search(
                    r"(?<![A-Za-z0-9])" + re.escape(case_sensitive_lower[term]) + r"(?![A-Za-z0-9])",
                    evidence_raw,
                )
            )
        else:
            in_blob = bool(re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", evidence_blob))
        if not (in_skills or in_blob):
            # Also check aliases that map to this canonical term inside evidence_blob
            for alias, canonical in SKILL_ALIASES.items():
                if canonical == term and re.search(_alias_pattern(alias), evidence_blob):
                    in_blob = True
                    break
        if in_skills or in_blob:
            matched.append(term)
        else:
            missing.append(term)

    ratio = len(matched) / len(jd_terms)
    return {
        "matched_skills": matched,
        "missing_keywords": missing,
        "deterministic_score": round(ratio * 100.0, 1),
    }


def compute_deterministic_ats_signals(
    parsed_data: Dict[str, Any],
    raw_text: str = "",
    layout_diagnostics: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Compute deterministic ATS readiness score (0-100) and parsability warnings."""
    score = 0.0
    warnings: List[str] = []
    notes: List[str] = []

    contact = parsed_data.get("contact") if isinstance(parsed_data.get("contact"), dict) else {}
    if contact.get("email"):
        score += 10
    else:
        warnings.append("Missing email address in extracted contact details.")
    if contact.get("phone"):
        score += 5
    else:
        warnings.append("Missing phone number in contact details.")
    if contact.get("linkedin") or contact.get("github") or contact.get("website"):
        score += 5

    experience = parsed_data.get("experience") or []
    education = parsed_data.get("education") or []
    skills = parsed_data.get("skills") if isinstance(parsed_data.get("skills"), dict) else {}
    hard_skills = skills.get("hard_skills") or []
    soft_skills = skills.get("soft_skills") or []

    if experience:
        score += 20
        dated = sum(1 for e in experience if isinstance(e, dict) and e.get("start_date") and e.get("end_date"))
        if dated == len(experience):
            score += 10
        elif any(isinstance(e, dict) and (e.get("start_date") or e.get("end_date")) for e in experience):
            if dated > 0:
                score += 5
            warnings.append("Some experience entries are missing start or end dates.")
        else:
            warnings.append("Experience entries lack employment dates (YYYY-MM).")
    else:
        warnings.append("No work experience section detected.")

    if education:
        score += 10
    else:
        warnings.append("No education section detected.")

    total_skills = len(hard_skills) + len(soft_skills)
    if total_skills >= 8:
        score += 20
    elif total_skills >= 4:
        score += 12
    elif total_skills > 0:
        score += 6
        warnings.append("Low extracted skill count; consider adding explicit technical skills.")
    else:
        warnings.append("No skills list extracted.")

    metric_hits = len(_METRIC_RE.findall(raw_text or ""))
    if metric_hits >= 3:
        score += 10
    elif metric_hits >= 1:
        score += 5
    else:
        warnings.append("Few or no quantifiable impact metrics (%, $, counts) detected.")

    layout = layout_diagnostics or {}
    layout_penalty = 0
    if layout:
        score += 10
        if layout.get("multi_column"):
            layout_penalty += 3
            warnings.append("Multi-column PDF layout detected; older ATS parsers may scramble reading order.")
        if layout.get("low_text_pages", 0) > 0:
            layout_penalty += 5
            warnings.append(
                f"{layout['low_text_pages']} page(s) have minimal extractable text (possible image/scanned content)."
            )
        if layout.get("tiny_text_spans", 0) > 0 or layout.get("white_text_spans", 0) > 0:
            layout_penalty += 5
            warnings.append("Hidden, tiny (<2.5pt), or near-white text spans detected in PDF.")
        if layout.get("table_count", 0) > 0:
            layout_penalty += 2
            warnings.append(f"DOCX uses {layout['table_count']} table(s); keep core content in standard paragraphs.")
        if layout.get("has_headers_or_footers"):
            warnings.append("DOCX headers/footers detected; avoid placing contact info solely in headers/footers.")
        notes.append(
            f"Format={layout.get('format', 'unknown')}, "
            f"words={layout.get('word_count', len((raw_text or '').split()))}, "
            f"pages={layout.get('page_count', 'n/a')}"
        )
        final_score = max(0.0, min(100.0, score - layout_penalty))
    else:
        # Scale out of the 90 evaluated non-layout points instead of awarding a free +10.
        final_score = max(0.0, min(100.0, (score / 90.0) * 100.0))

    return {
        "deterministic_score": round(final_score, 1),
        "parsability_warnings": warnings,
        "diagnostics_summary": "; ".join(notes) if notes else "Plain text diagnostics evaluated.",
    }
