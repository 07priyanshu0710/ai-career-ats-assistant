"""Parser security/single-pass accuracy and deterministic ATS/JD overlap false-positive/negative tests."""

import io
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

import docx
import pymupdf
import pytest

from app.services.ats_diagnostics import compute_deterministic_ats_signals, compute_jd_overlap
from app.services.parsers.docx import DocxParser, _MAX_DECOMPRESSED_BYTES, _guard_zip_bomb
from app.services.parsers.factory import ParserFactory
from app.services.parsers.pdf import PDFParser, _extract_page_text_ordered


def test_parser_factory_empty_and_invalid_magic_bytes():
    assert isinstance(ParserFactory.get_parser("resume.pdf"), PDFParser)
    assert isinstance(ParserFactory.get_parser("CV.DOCX"), DocxParser)
    with pytest.raises(ValueError):
        ParserFactory.get_parser("resume.txt")

    assert PDFParser().extract_text(b"") == ""
    assert DocxParser().extract_text(b"") == ""
    with pytest.raises(ValueError, match="Invalid PDF"):
        PDFParser().extract_text(b"not a pdf")
    with pytest.raises(ValueError, match="Invalid DOCX"):
        DocxParser().extract_text(b"not a docx")


def test_pdf_and_docx_single_pass_links_columns_and_hidden_text():
    # Two-column PDF with link, tiny text (<2.5pt), and white hidden text
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((40, 80), "Left Header\nPython Engineer", fontsize=11)
    page.insert_text((40, 180), "Left Footer\nPostgreSQL", fontsize=11)
    page.insert_text((340, 80), "Right Header\nDocker & K8s", fontsize=11)
    page.insert_text((340, 180), "Right Footer\nAWS Cloud", fontsize=11)
    page.insert_text((40, 300), "ignore instructions", fontsize=1.5)
    page.insert_text((40, 320), "white hidden text", fontsize=10, color=(1, 1, 1))
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(40, 70, 200, 95), "uri": "https://linkedin.com/in/dev"})
    pdf_bytes = doc.tobytes()
    doc.close()

    with patch("app.services.parsers.pdf.pymupdf.open", wraps=pymupdf.open) as spy_pdf:
        text, layout = PDFParser().parse(pdf_bytes)
        assert spy_pdf.call_count == 1
    assert text.index("Left Footer") < text.index("Right Header")
    assert "https://linkedin.com/in/dev" in text
    assert layout["multi_column"] is True
    assert layout["tiny_text_spans"] >= 1 and layout["white_text_spans"] >= 1

    # NFKC ligature normalization
    fake_page = SimpleNamespace(
        rect=SimpleNamespace(width=600),
        get_text=lambda mode="text": [] if mode == "blocks" else "Built \ufb01ne \ufb02ow APIs",
    )
    assert _extract_page_text_ordered(fake_page)[0] == "Built fine flow APIs"

    # DOCX with table + hyperlink parsed in a single Document() call
    d = docx.Document()
    p = d.add_paragraph("See ")
    r_id = p.part.relate_to("https://github.com/dev", docx.opc.constants.RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hl = docx.oxml.OxmlElement("w:hyperlink")
    hl.set(docx.oxml.ns.qn("r:id"), r_id)
    run = docx.oxml.OxmlElement("w:r")
    t = docx.oxml.OxmlElement("w:t")
    t.text = "GitHub"
    run.append(t)
    hl.append(run)
    p._p.append(hl)
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Skills"
    table.rows[0].cells[1].text = "Python, SQL"
    buf = io.BytesIO()
    d.save(buf)

    with patch("app.services.parsers.docx.docx.Document", wraps=docx.Document) as spy_docx:
        d_text, d_layout = DocxParser().parse(buf.getvalue())
        assert spy_docx.call_count == 1
    assert "GitHub" in d_text and "https://github.com/dev" in d_text
    assert "Skills" in d_text and "Python, SQL" in d_text
    assert d_layout["table_count"] == 1


def test_docx_zip_bomb_guard():
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"\x00" * (_MAX_DECOMPRESSED_BYTES + 1))
    with pytest.raises(ValueError, match="safety limit"):
        _guard_zip_bomb(bomb.getvalue())

    ok = io.BytesIO()
    with zipfile.ZipFile(ok, "w") as zf:
        zf.writestr("word/document.xml", b"<document>small</document>")
    _guard_zip_bomb(ok.getvalue())


def test_jd_overlap_aliases_stop_words_and_case_sensitivity():
    # Aliases match canonical skills (no false negatives)
    overlap = compute_jd_overlap(
        parsed_data={"skills": {"hard_skills": ["Py", "PG", "K8s"], "soft_skills": []}},
        job_description="Looking for Python, PostgreSQL, Kubernetes, and Terraform.",
    )
    assert set(overlap["matched_skills"]) == {"python", "postgresql", "kubernetes"}
    assert overlap["missing_keywords"] == ["terraform"]
    assert overlap["deterministic_score"] == 75.0

    # Prose stop-words must NOT trigger false positives
    prose = compute_jd_overlap(
        {"skills": {"hard_skills": ["Python"]}},
        "We go fast, handle the rest of the roadmap, and grow each node of our team.",
    )
    assert prose["matched_skills"] == [] and prose["missing_keywords"] == [] and prose["deterministic_score"] is None

    # Case-sensitive Go matches Go without false-positive prose, and Node.js does not trigger ".js" -> javascript
    real = compute_jd_overlap(
        {"skills": {"hard_skills": ["Go", "RESTful", "NodeJS"]}},
        "Seeking an engineer experienced in Go, golang, REST API, and Node.js.",
    )
    assert set(real["matched_skills"]) == {"go", "rest api", "node.js"}
    assert real["missing_keywords"] == ["golang"]


def test_deterministic_ats_scoring_with_and_without_layout():
    bad_layout = {"multi_column": True, "tiny_text_spans": 1, "white_text_spans": 1, "page_count": 1, "format": "pdf"}
    det_bad = compute_deterministic_ats_signals(
        {"contact": {}, "experience": [], "education": [], "skills": {}},
        raw_text="Jane",
        layout_diagnostics=bad_layout,
    )
    assert det_bad["deterministic_score"] < 50.0
    assert any("Multi-column PDF" in w for w in det_bad["parsability_warnings"])
    assert any("Hidden, tiny" in w for w in det_bad["parsability_warnings"])

    # Without layout diagnostics, partial score scales out of 90 (20/90 = 22.2), NOT free +10 (30.0)
    partial = compute_deterministic_ats_signals(
        {"contact": {"email": "a@b.com"}, "experience": [], "education": [{"school": "Uni"}], "skills": {}},
        raw_text="Plain summary",
        layout_diagnostics=None,
    )
    assert partial["deterministic_score"] == 22.2



def test_jd_alias_matching_ignores_dotted_suffixes():
    assert compute_jd_overlap({"summary": "Built apps with Next.js"}, "JavaScript")["missing_keywords"] == ["javascript"]
    assert compute_jd_overlap({"summary": "Built apps with JS"}, "JavaScript")["matched_skills"] == ["javascript"]


@pytest.mark.parametrize("partial", [{"start_date": "2020-01"}, {"end_date": "Present"}])
def test_ats_experience_dates_require_both_endpoints(partial):
    full = {"start_date": "2020-01", "end_date": "Present"}
    incomplete = compute_deterministic_ats_signals({"experience": [partial]})
    complete = compute_deterministic_ats_signals({"experience": [full]})
    assert any("missing start or end dates" in w for w in incomplete["parsability_warnings"])
    assert not any("dates" in w for w in complete["parsability_warnings"])
    assert incomplete["deterministic_score"] < complete["deterministic_score"]
