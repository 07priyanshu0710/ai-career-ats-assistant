"""Generate an ATS-safe single-column DOCX resume from structured profile data."""

import io
from typing import Any, Dict, List

import docx
from docx.shared import Pt


def _apply_bullet_replacements(
    text: str, replacements: List[Dict[str, str]]
) -> str:
    if not text or not replacements:
        return text
    edits: list[tuple[int, int, str]] = []
    for item in replacements:
        orig = (item.get("original") or "").strip()
        rewritten = (item.get("rewritten") or "").strip()
        if not orig or not rewritten:
            continue
        start = text.find(orig)
        while start != -1:
            end = start + len(orig)
            if all(end <= lo or start >= hi for lo, hi, _ in edits):
                edits.append((start, end, rewritten))
                break
            start = text.find(orig, start + 1)

    parts = []
    cursor = 0
    for start, end, rewritten in sorted(edits):
        parts.extend((text[cursor:start], rewritten))
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def build_ats_resume_docx(
    parsed_data: Dict[str, Any],
    tailored_bullets: List[Dict[str, str]] | None = None,
) -> bytes:
    """Build a clean, single-column ATS-parseable DOCX document in memory."""
    doc = docx.Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    name = (parsed_data.get("name") or "Candidate").strip()
    heading = doc.add_heading(name, level=0)
    if heading.runs:
        heading.runs[0].font.size = Pt(18)

    contact = parsed_data.get("contact") if isinstance(parsed_data.get("contact"), dict) else {}
    contact_parts = [
        str(contact.get(k)).strip()
        for k in ("email", "phone", "location", "linkedin", "github", "website")
        if contact.get(k)
    ]
    if contact_parts:
        doc.add_paragraph(" | ".join(contact_parts))

    if parsed_data.get("summary"):
        doc.add_heading("Professional Summary", level=1)
        doc.add_paragraph(str(parsed_data["summary"]).strip())

    skills = parsed_data.get("skills") if isinstance(parsed_data.get("skills"), dict) else {}
    hard = [str(s).strip() for s in (skills.get("hard_skills") or []) if s]
    soft = [str(s).strip() for s in (skills.get("soft_skills") or []) if s]
    if hard or soft:
        doc.add_heading("Skills", level=1)
        if hard:
            doc.add_paragraph(f"Technical: {', '.join(hard)}")
        if soft:
            doc.add_paragraph(f"Core Competencies: {', '.join(soft)}")

    experience = parsed_data.get("experience") or []
    if experience:
        doc.add_heading("Experience", level=1)
        replacements = tailored_bullets or []
        for exp in experience:
            if not isinstance(exp, dict):
                continue
            title = exp.get("job_title") or "Role"
            company = exp.get("company") or ""
            dates = " - ".join(p for p in (exp.get("start_date"), exp.get("end_date")) if p)
            header = f"{title} — {company}" if company else title
            if dates:
                header = f"{header} ({dates})"
            p = doc.add_paragraph()
            run = p.add_run(header)
            run.bold = True

            desc = _apply_bullet_replacements(str(exp.get("description") or "").strip(), replacements)
            if desc:
                for line in [ln.strip() for ln in desc.splitlines() if ln.strip()]:
                    doc.add_paragraph(line.lstrip("-*• "), style="List Bullet")

    projects = parsed_data.get("projects") or []
    if projects:
        doc.add_heading("Projects", level=1)
        for proj in projects:
            if not isinstance(proj, dict):
                continue
            pname = proj.get("name") or "Project"
            techs = [str(t) for t in (proj.get("technologies") or []) if t]
            label = f"{pname} ({', '.join(techs)})" if techs else pname
            p = doc.add_paragraph()
            run = p.add_run(label)
            run.bold = True
            if proj.get("description"):
                doc.add_paragraph(str(proj["description"]).strip())

    education = parsed_data.get("education") or []
    if education:
        doc.add_heading("Education", level=1)
        for edu in education:
            if not isinstance(edu, dict):
                continue
            deg = edu.get("degree") or ""
            major = edu.get("major") or ""
            inst = edu.get("institution") or ""
            year = edu.get("graduation_year")
            deg_str = f"{deg} in {major}".strip() if major else deg
            line = " — ".join(p for p in (deg_str, inst) if p)
            if year:
                line = f"{line} ({year})"
            if line:
                doc.add_paragraph(line)

    certs = [str(c).strip() for c in (parsed_data.get("certifications") or []) if c]
    if certs:
        doc.add_heading("Certifications", level=1)
        doc.add_paragraph(", ".join(certs))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
