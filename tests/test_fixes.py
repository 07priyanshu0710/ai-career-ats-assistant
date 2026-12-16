import asyncio

import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from app.core.ai.utils import clean_json_response, extract_json
from app.core.ai.providers.gemini import GeminiProvider
from app.core.ai.providers.groq import GroqProvider
from app.services.chunker import chunk_text


def test_clean_json_response():
    assert clean_json_response('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert clean_json_response('plain') == 'plain'


def test_extract_json_plain():
    assert extract_json('{"name": "x"}') == {"name": "x"}


def test_extract_json_wrapped_in_prose():
    # Groq's json_object mode frequently wraps the payload in commentary
    result = extract_json('Here is the extracted profile: {"name": "John", "skills": []} - hope this helps')
    assert result == {"name": "John", "skills": []}


def test_extract_json_rejects_garbage():
    with pytest.raises(ValueError):
        extract_json("no json here at all")


def test_extract_json_handles_think_blocks_fences_and_arrays():
    with_think = '<think>Considering {"draft": 1}</think>\nSure, here is the JSON:\n```json\n{"ok": true}\n```'
    assert extract_json(with_think) == {"ok": True}
    assert extract_json('Result: [{"index": 0}]') == [{"index": 0}]


def test_chunk_text_splits_oversized_paragraph():
    """A single paragraph longer than chunk_size must be split at character level."""
    long_paragraph = "x" * 13536
    chunks = chunk_text(long_paragraph, chunk_size=500, chunk_overlap=50)

    assert len(chunks) > 10
    assert all(len(c) <= 500 for c in chunks)
    # Reconstructing the split text must not lose content
    assert len("".join(chunks)) >= len(long_paragraph)


def test_chunk_text_normal_paragraphs_unchanged():
    assert chunk_text("P1.\n\nP2.\n\nP3.", chunk_size=100, chunk_overlap=10) == ["P1.\n\nP2.\n\nP3."]
    assert chunk_text("") == []
    assert chunk_text(None) == []


@pytest.mark.asyncio
@patch("app.services.ats.get_llm_provider")
async def test_ats_valid_output_is_validated_and_returned(mock_get_llm):
    """A structurally valid LLM response must pass validation and be returned."""
    from app.services.ats import ATSService

    mock_llm = MagicMock()
    mock_llm.generate = AsyncMock(return_value="""
        Here is your feedback: {
            "score": 91.5,
            "formatting_feedback": "Clean single-column layout.",
            "skills_feedback": "Strong keyword coverage.",
            "completeness_feedback": "All sections present.",
            "suggestions": ["Add metrics."]
        }
    """)
    mock_get_llm.return_value = mock_llm

    feedback = await ATSService().generate_ats_feedback(
        parsed_data={"name": "Alice", "skills": {"hard_skills": ["Python"]}},
        raw_text=""
    )

    assert feedback["score"] == 91.5
    assert feedback["suggestions"] == ["Add metrics."]


@pytest.mark.asyncio
@patch("app.services.ats.get_llm_provider")
async def test_ats_invalid_output_is_reported(mock_get_llm):
    """A structurally invalid LLM response must not become a fabricated score."""
    from app.services.ats import ATSGenerationError, ATSService, _ats_cache

    _ats_cache.clear()  # isolate from other tests sharing the same content key
    mock_llm = MagicMock()
    # Missing required fields (suggestions) and a non-numeric score
    mock_llm.generate = AsyncMock(return_value='{"score": "not-a-number"}')
    mock_get_llm.return_value = mock_llm

    with pytest.raises(ATSGenerationError):
        await ATSService().generate_ats_feedback(
            parsed_data={"name": "Alice", "skills": {"hard_skills": ["Python"]}},
            raw_text=""
        )


def test_docx_zip_bomb_guard_rejects_oversized_archive():
    """
    A DOCX whose parts declare a huge uncompressed size must be rejected before
    python-docx decompresses it into memory.
    """
    import io
    import zipfile

    from app.services.parsers.docx import _guard_zip_bomb, _MAX_DECOMPRESSED_BYTES

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "word/document.xml",
            b"\x00" * (_MAX_DECOMPRESSED_BYTES + 1)  # ~100MB, compresses to ~100KB
        )

    with pytest.raises(ValueError, match="safety limit"):
        _guard_zip_bomb(buf.getvalue())


def test_docx_zip_bomb_guard_allows_normal_archive():
    """A small, legitimate DOCX archive passes the guard untouched."""
    import io
    import zipfile

    from app.services.parsers.docx import _guard_zip_bomb

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", b"<document>small</document>")

    _guard_zip_bomb(buf.getvalue())  # must not raise


@pytest.mark.parametrize("llm_output", [
    '["not", "an", "object"]',
    '{"name": "Broken", "contact": "not-an-object", "skills": {}}',
])
def test_upload_invalid_llm_output_falls_back(llm_output):
    """
    When the extraction model returns valid-but-non-object JSON (e.g. a list),
    the upload must still succeed with a fallback profile instead of a 500.
    """
    import uuid

    import fitz
    from fastapi.testclient import TestClient

    from app.main import app
    from tests.test_security import _register_and_login

    with TestClient(app) as client:
        email = f"fallback-{uuid.uuid4()}@example.com"
        token = _register_and_login(client, email, "fallback123")

        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
             patch("app.api.endpoints.resumes.VectorDBService") as mock_vector_db_cls, \
             patch("app.api.endpoints.resumes.EmbeddingsService") as mock_embeddings_cls:
            mock_llm = MagicMock()
            mock_llm.generate = AsyncMock(return_value=llm_output)
            mock_get_llm.return_value = mock_llm

            mock_embeddings = MagicMock()
            mock_embeddings.generate_embeddings_batch = AsyncMock(
                side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts]
            )
            mock_embeddings_cls.return_value = mock_embeddings

            mock_vector_db = MagicMock()
            mock_vector_db.upsert_chunks = AsyncMock()
            mock_vector_db.delete_resume_points = AsyncMock()
            mock_vector_db_cls.return_value = mock_vector_db

            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((50, 50), "Fallback User")
            pdf_bytes = doc.write()
            doc.close()

            resp = client.post(
                "/api/v1/resumes/upload",
                files={"file": ("fallback.pdf", pdf_bytes, "application/pdf")},
                headers={"Authorization": f"Bearer {token}"}
            )

        assert resp.status_code == 201
        profile = resp.json()["parsed_profile"]
        # Fallback profile derived from the account email (not a 500)
        assert profile["name"] == email.split("@")[0].title()
        assert profile["skills"] == {"hard_skills": [], "soft_skills": []}
