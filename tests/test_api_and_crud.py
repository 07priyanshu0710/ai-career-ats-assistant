"""API lifecycle, ownership isolation, input validation, and career-kit tests."""

import io
import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import docx
import pytest
from fastapi.testclient import TestClient

from app.agents.workflow import build_candidate_summary
from app.main import app
from tests.helpers import make_pdf, register_and_login, upload_sample_resume


@patch("app.main._check_qdrant", new_callable=AsyncMock)
@patch("app.main._check_database", new_callable=AsyncMock)
def test_health_dependencies_ok_and_degraded(mock_db, mock_qdrant):
    with TestClient(app) as client:
        ok = client.get("/health/dependencies")
        assert ok.status_code == 200
        assert ok.json() == {"status": "ok", "dependencies": {"postgres": "ok", "qdrant": "ok"}}

        mock_qdrant.side_effect = RuntimeError("internal secret error")
        degraded = client.get("/health/dependencies")
        assert degraded.status_code == 503
        assert degraded.json() == {"status": "degraded", "dependencies": {"postgres": "ok", "qdrant": "error"}}
        assert "internal secret error" not in degraded.text


def test_resume_lifecycle_ownership_and_qdrant_failure():
    with TestClient(app) as client:
        owner_token = register_and_login(client, f"life-owner-{uuid.uuid4()}@example.com")
        other_token = register_and_login(client, f"life-other-{uuid.uuid4()}@example.com")
        owner_h = {"Authorization": f"Bearer {owner_token}"}
        other_h = {"Authorization": f"Bearer {other_token}"}

        # Unauthenticated upload/list/delete rejected
        assert client.get("/api/v1/resumes").status_code == 401
        assert client.post(
            "/api/v1/resumes/upload",
            files={"file": ("x.pdf", make_pdf(), "application/pdf")},
        ).status_code == 401

        # Long filename preserves extension within 500 chars
        long_name = ("a" * 520) + ".pdf"
        resume_id = upload_sample_resume(client, owner_h, filename=long_name)
        assert client.delete(f"/api/v1/resumes/{resume_id}").status_code == 401

        listed = client.get("/api/v1/resumes", headers=owner_h)
        assert listed.status_code == 200
        entry = next(i for i in listed.json() if i["id"] == resume_id)
        assert len(entry["filename"]) <= 500 and entry["filename"].endswith(".pdf")

        # Cross-user get/delete forbidden; unknown id 404
        assert client.get(f"/api/v1/resumes/{resume_id}", headers=other_h).status_code == 403
        assert client.delete(f"/api/v1/resumes/{resume_id}", headers=other_h).status_code == 403
        assert client.delete("/api/v1/resumes/99999", headers=owner_h).status_code == 404

        # Qdrant outage during delete must return 503 and retain SQL row
        with patch("app.api.endpoints.resumes.VectorDBService") as mock_vdb_cls:
            mock_vdb = MagicMock()
            mock_vdb.delete_resume_points = AsyncMock(side_effect=RuntimeError("Qdrant down"))
            mock_vdb_cls.return_value = mock_vdb
            assert client.delete(f"/api/v1/resumes/{resume_id}", headers=owner_h).status_code == 503
        assert client.get(f"/api/v1/resumes/{resume_id}", headers=owner_h).status_code == 200

        # Healthy delete removes Qdrant points and SQL row
        with patch("app.api.endpoints.resumes.VectorDBService") as mock_vdb_cls:
            mock_vdb = MagicMock()
            mock_vdb.delete_resume_points = AsyncMock()
            mock_vdb_cls.return_value = mock_vdb
            assert client.delete(f"/api/v1/resumes/{resume_id}", headers=owner_h).status_code == 204
            mock_vdb.delete_resume_points.assert_awaited_once_with(resume_id=resume_id)
        assert client.get(f"/api/v1/resumes/{resume_id}", headers=owner_h).status_code == 404


def test_resume_patch_profile_two_phase_reindex_and_truncation_flag():
    with TestClient(app) as client:
        owner_h = {"Authorization": f"Bearer {register_and_login(client, f'po-{uuid.uuid4()}@example.com')}"}
        other_h = {"Authorization": f"Bearer {register_and_login(client, f'px-{uuid.uuid4()}@example.com')}"}

        parser = MagicMock()
        parser.parse.return_value = ("Python Developer " * 1200, {})
        with patch("app.api.endpoints.resumes.ParserFactory.get_parser", return_value=parser), \
             patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
             patch("app.api.endpoints.resumes.EmbeddingsService") as mock_emb_cls, \
             patch("app.api.endpoints.resumes.VectorDBService") as mock_vdb_cls:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = json.dumps({"name": "Long CV", "skills": {"hard_skills": ["Python"], "soft_skills": []}})
            mock_get_llm.return_value = mock_llm
            mock_emb = MagicMock()
            mock_emb.generate_embeddings_batch = AsyncMock(side_effect=lambda texts, **kw: [[0.1] * 768 for _ in texts])
            mock_emb_cls.return_value = mock_emb
            mock_vdb = MagicMock()
            mock_vdb.upsert_chunks = AsyncMock(return_value=["p1"])
            mock_vdb_cls.return_value = mock_vdb

            up = client.post(
                "/api/v1/resumes/upload",
                files={"file": ("long.pdf", b"%PDF-1.4 fake", "application/pdf")},
                headers=owner_h,
            )
            assert up.status_code == 201
            assert up.json()["text_truncated"] is True
            resume_id = up.json()["id"]

        ats_url = f"/api/v1/resumes/{resume_id}/ats-feedback"
        ats_payload = {
            "score": 70, "formatting_feedback": "Good", "skills_feedback": "Good",
            "completeness_feedback": "Good", "suggestions": ["Add metrics"],
        }
        with patch("app.services.ats.get_llm_provider") as factory:
            factory.return_value.generate = AsyncMock(return_value=json.dumps(ats_payload))
            assert client.post(ats_url, headers=owner_h).json()["score"] == 70

        updated_profile = {
            "name": "Alice Updated",
            "summary": "Senior Backend Engineer",
            "contact": {"email": "alice@example.com", "github": "https://github.com/alice"},
            "education": [],
            "experience": [],
            "projects": [{"name": "ATS Engine", "description": "Built RAG", "technologies": ["FastAPI"]}],
            "certifications": ["AWS SAA"],
            "skills": {"hard_skills": ["Python", "Kubernetes"], "soft_skills": []},
        }
        with patch("app.api.endpoints.resumes.EmbeddingsService") as mock_emb_cls, \
             patch("app.api.endpoints.resumes.VectorDBService") as mock_vdb_cls:
            mock_emb = MagicMock()
            mock_emb.generate_embeddings_batch = AsyncMock(side_effect=lambda texts, **kw: [[0.2] * 768 for _ in texts])
            mock_emb_cls.return_value = mock_emb
            mock_vdb = MagicMock()
            mock_vdb.upsert_chunks = AsyncMock(return_value=["new-1"])
            mock_vdb.delete_resume_points = AsyncMock()
            mock_vdb_cls.return_value = mock_vdb

            assert client.patch(f"/api/v1/resumes/{resume_id}", json={"parsed_profile": updated_profile}, headers=other_h).status_code == 403
            resp = client.patch(f"/api/v1/resumes/{resume_id}", json={"parsed_profile": updated_profile}, headers=owner_h)
            assert resp.status_code == 200
            assert resp.json()["parsed_profile"]["name"] == "Alice Updated"
            mock_vdb.upsert_chunks.assert_awaited_once()
            mock_vdb.delete_resume_points.assert_awaited_once_with(resume_id=resume_id, exclude_ids={"new-1"})

        assert resp.json()["ats_feedback"] is None
        assert client.get(f"/api/v1/resumes/{resume_id}", headers=owner_h).json()["ats_feedback"] is None
        with patch("app.services.ats.get_llm_provider") as factory:
            factory.return_value.generate = AsyncMock(return_value=json.dumps({**ats_payload, "score": 85}))
            assert client.post(ats_url, headers=owner_h).json()["score"] == 85
            assert "Alice Updated" in factory.return_value.generate.call_args.kwargs["prompt"]

        summary = build_candidate_summary(updated_profile)
        assert "Project: ATS Engine [FastAPI]" in summary and "Certifications: AWS SAA" in summary


def test_upload_commit_failure_cleans_up_vectors():
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {register_and_login(client, f'comp-{uuid.uuid4()}@example.com')}"}
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm, \
             patch("app.api.endpoints.resumes.VectorDBService") as mock_vdb_cls, \
             patch("app.api.endpoints.resumes.EmbeddingsService") as mock_emb_cls:
            mock_llm = AsyncMock()
            mock_llm.generate.return_value = json.dumps({"name": "Comp", "skills": {"hard_skills": [], "soft_skills": []}})
            mock_get_llm.return_value = mock_llm
            mock_emb = MagicMock()
            mock_emb.generate_embeddings_batch = AsyncMock(return_value=[[0.1] * 768])
            mock_emb_cls.return_value = mock_emb
            mock_vdb = MagicMock()
            mock_vdb.upsert_chunks = AsyncMock(return_value=["p1"])
            mock_vdb.delete_resume_points = AsyncMock()
            mock_vdb_cls.return_value = mock_vdb

            with patch("sqlalchemy.ext.asyncio.AsyncSession.commit", new=AsyncMock(side_effect=RuntimeError("DB down"))):
                resp = client.post(
                    "/api/v1/resumes/upload",
                    files={"file": ("comp.pdf", make_pdf(), "application/pdf")},
                    headers=headers,
                )
            assert resp.status_code == 500
            mock_vdb.delete_resume_points.assert_awaited_once()


@pytest.mark.parametrize("llm_output", [
    "Here is a prose summary with no JSON.",
    '["not", "an", "object"]',
    '{"name": "Broken", "contact": "not-an-object", "skills": {}}',
])
def test_upload_malformed_llm_output_falls_back(llm_output):
    with TestClient(app) as client:
        email = f"fallback-{uuid.uuid4()}@example.com"
        headers = {"Authorization": f"Bearer {register_and_login(client, email)}"}
        resume_id = upload_sample_resume(client, headers, llm_payload=llm_output)
        detail = client.get(f"/api/v1/resumes/{resume_id}", headers=headers)
        assert detail.status_code == 200
        profile = detail.json()["parsed_profile"]
        assert profile["name"] == email.split("@")[0].title()
        assert profile["skills"] == {"hard_skills": [], "soft_skills": []}


def test_account_me_delete_cleans_vectors_and_revokes_token():
    with TestClient(app) as client:
        email = f"acct-{uuid.uuid4()}@example.com"
        headers = {"Authorization": f"Bearer {register_and_login(client, email)}"}
        assert client.get("/api/v1/auth/me", headers=headers).json()["email"] == email

        resume_id = upload_sample_resume(client, headers)
        with patch("app.api.endpoints.auth.VectorDBService") as mock_vdb_cls:
            mock_vdb = MagicMock()
            mock_vdb.delete_resume_points = AsyncMock()
            mock_vdb_cls.return_value = mock_vdb
            assert client.delete("/api/v1/auth/me", headers=headers).status_code == 204
            mock_vdb.delete_resume_points.assert_awaited_once_with(resume_id=resume_id)

        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
        other_token = register_and_login(client, f'acct-other-{uuid.uuid4()}@example.com')
        other_headers = {"Authorization": f"Bearer {other_token}"}
        # Ownership checks return 403 for an existing row, even one with no owner.
        assert client.get(f"/api/v1/resumes/{resume_id}", headers=other_headers).status_code == 404


def test_endpoints_auth_ownership_validation_and_eval_failure():
    with TestClient(app) as client:
        owner_h = {"Authorization": f"Bearer {register_and_login(client, f'eo-{uuid.uuid4()}@example.com')}"}
        other_h = {"Authorization": f"Bearer {register_and_login(client, f'ex-{uuid.uuid4()}@example.com')}"}
        resume_id = upload_sample_resume(client, owner_h)

        # Unauthenticated & missing resource
        assert client.post(f"/api/v1/resumes/{resume_id}/match-jd", json={"job_description": "Python"}).status_code == 401
        assert client.post("/api/v1/resumes/99999/chat", json={"query": "Skills?"}, headers=owner_h).status_code == 404

        # Cross-user ownership enforcement across AI endpoints
        assert client.post(f"/api/v1/resumes/{resume_id}/match-jd", json={"job_description": "Python"}, headers=other_h).status_code == 403
        assert client.post(f"/api/v1/resumes/{resume_id}/match-jds", json={"job_descriptions": ["Python"]}, headers=other_h).status_code == 403
        assert client.post(f"/api/v1/resumes/{resume_id}/ats-feedback", headers=other_h).status_code == 403
        assert client.post(f"/api/v1/resumes/{resume_id}/chat", json={"query": "Skills?"}, headers=other_h).status_code == 403
        assert client.post(f"/api/v1/resumes/{resume_id}/optimize-bullet", json={"bullet_point": "Built APIs"}, headers=other_h).status_code == 403
        assert client.get(f"/api/v1/resumes/{resume_id}/match-history", headers=other_h).status_code == 403

        # Empty/whitespace (400) and oversized (422) input validation
        assert client.post(f"/api/v1/resumes/{resume_id}/chat", json={"query": "   "}, headers=owner_h).status_code == 400
        assert client.post(f"/api/v1/resumes/{resume_id}/chat", json={"query": "q" * 2001}, headers=owner_h).status_code == 422
        assert client.post(f"/api/v1/resumes/{resume_id}/match-jd", json={"job_description": " \n\t "}, headers=owner_h).status_code == 400
        assert client.post(f"/api/v1/resumes/{resume_id}/match-jd", json={"job_description": "j" * 10001}, headers=owner_h).status_code == 422
        assert client.post(f"/api/v1/resumes/{resume_id}/optimize-bullet", json={"bullet_point": "   "}, headers=owner_h).status_code == 400

        # Failed LangGraph evaluation surfaces HTTP 503
        with patch("app.api.endpoints.resumes.app_graph") as mock_graph:
            mock_graph.ainvoke = AsyncMock(return_value={"evaluation_failed": True, "match_score": 0.0})
            assert client.post(
                f"/api/v1/resumes/{resume_id}/match-jd",
                json={"job_description": "Python developer"},
                headers=owner_h,
            ).status_code == 503

        # Successful match persists history and owner can delete it
        with patch("app.api.endpoints.resumes.app_graph") as mock_graph:
            mock_graph.ainvoke = AsyncMock(return_value={
                "evaluation_failed": False,
                "match_score": 82.0,
                "evaluation_reasoning": "Strong match.",
                "matched_skills": ["Python"],
                "missing_keywords": ["Kubernetes"],
            })
            ok = client.post(
                f"/api/v1/resumes/{resume_id}/match-jd",
                json={"job_description": "Python Kubernetes"},
                headers=owner_h,
            )
            assert ok.status_code == 200
        hist = client.get(f"/api/v1/resumes/{resume_id}/match-history", headers=owner_h).json()
        assert len(hist) == 1 and hist[0]["match_score"] == 82.0
        assert client.delete(f"/api/v1/resumes/{resume_id}/match-history/{hist[0]['id']}", headers=owner_h).status_code == 204
        assert client.get(f"/api/v1/resumes/{resume_id}/match-history", headers=owner_h).json() == []
        with patch("app.api.endpoints.resumes.app_graph") as graph, \
             patch("app.api.endpoints.resumes._consume_daily_ai_budget") as consume:
            graph.ainvoke = AsyncMock()
            rematch = client.post(
                f"/api/v1/resumes/{resume_id}/match-jd",
                json={"job_description": "Python Kubernetes"},
                headers=owner_h,
            )
            assert rematch.status_code == 200 and rematch.json() == ok.json()
            graph.ainvoke.assert_not_awaited()
            consume.assert_not_called()
        restored = client.get(f"/api/v1/resumes/{resume_id}/match-history", headers=owner_h).json()
        assert len(restored) == 1 and restored[0]["match_score"] == 82.0



@pytest.mark.parametrize(("tool", "empty", "valid"), [
    ("cover-letter", {"cover_letter": "  "}, {"cover_letter": "Dear hiring team."}),
    ("interview-prep", {"questions": []}, {"questions": [
        {"question": "How?", "category": "Technical", "focus_skill": "Python", "star_outline": "Built APIs."},
    ]}),
])
def test_empty_career_tool_output_is_not_cached_or_charged(tool, empty, valid):
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {register_and_login(client, f'empty-{uuid.uuid4()}@example.com')}"}
        resume_id = upload_sample_resume(client, headers)
        url = f"/api/v1/resumes/{resume_id}/{tool}"
        with patch("app.api.endpoints.resumes.get_llm_provider") as factory, \
             patch("app.api.endpoints.resumes._consume_daily_ai_budget") as consume:
            generate = AsyncMock(side_effect=[json.dumps(empty), json.dumps(valid)])
            factory.return_value.generate = generate
            payload = {"job_description": "Python development"}
            assert client.post(url, json=payload, headers=headers).status_code == 503
            consume.assert_not_called()
            assert client.post(url, json=payload, headers=headers).json() == valid
            assert generate.await_count == 2
            consume.assert_called_once()


def test_docx_tailoring_only_replaces_original_occurrences():
    from app.services.docx_export import build_ats_resume_docx

    data = {"experience": [{"description": "Built APIs\nAdded caching\nAdded caching"}]}
    rewrites = [
        {"original": "Built APIs", "rewritten": "Built APIs and Added caching"},
        {"original": "Added caching", "rewritten": "Reduced latency with caching"},
    ]
    document = docx.Document(io.BytesIO(build_ats_resume_docx(data, rewrites)))
    assert [p.text for p in document.paragraphs if p.style.name == "List Bullet"] == [
        "Built APIs and Added caching", "Reduced latency with caching", "Added caching",
    ]


def test_career_kit_docx_export_and_tracker_validation():
    with TestClient(app) as client:
        owner_h = {"Authorization": f"Bearer {register_and_login(client, f'ck-{uuid.uuid4()}@example.com')}"}
        other_h = {"Authorization": f"Bearer {register_and_login(client, f'ckx-{uuid.uuid4()}@example.com')}"}
        resume_id = upload_sample_resume(client, owner_h, filename='José "CV" — Final.pdf')

        # Tailored DOCX export replaces bullet and sanitizes quotes/unicode in Content-Disposition
        exported = client.post(
            f"/api/v1/resumes/{resume_id}/export-docx",
            json={"tailored_bullets": [{"original": "Built backend APIs", "rewritten": "Scaled FastAPI services by [X%]"}]},
            headers=owner_h,
        )
        assert exported.status_code == 200
        disp = exported.headers["content-disposition"]
        assert disp.endswith('-tailored.docx"') and '"' not in disp.split('filename="', 1)[1][:-1]
        doc = docx.Document(io.BytesIO(exported.content))
        assert "Scaled FastAPI services by [X%]" in "\n".join(p.text for p in doc.paragraphs)

        # Cover letter & interview prep
        with patch("app.api.endpoints.resumes.get_llm_provider") as mock_get_llm:
            mock_llm = AsyncMock()
            mock_llm.generate.side_effect = [
                json.dumps({"cover_letter": "Dear Acme Team, I build Python APIs."}),
                json.dumps({"questions": [{"question": "How?", "category": "Technical", "focus_skill": "FastAPI", "star_outline": "Built APIs."}]}),
            ]
            mock_get_llm.return_value = mock_llm
            cl = client.post(f"/api/v1/resumes/{resume_id}/cover-letter", json={"job_description": "Python FastAPI", "company_name": "Acme"}, headers=owner_h)
            assert cl.status_code == 200 and "Acme" in cl.json()["cover_letter"]
            prep = client.post(f"/api/v1/resumes/{resume_id}/interview-prep", json={"job_description": "Python FastAPI"}, headers=owner_h)
            assert prep.status_code == 200 and prep.json()["questions"][0]["focus_skill"] == "FastAPI"

        # Application Tracker CRUD, ownership, pagination, and strict null/blank rejection
        assert client.post("/api/v1/applications", json={"company": "   ", "role_title": "Eng"}, headers=owner_h).status_code == 422
        created = client.post(
            "/api/v1/applications",
            json={"company": "Acme", "role_title": "Backend Engineer", "status": "applied", "resume_id": resume_id},
            headers=owner_h,
        )
        assert created.status_code == 201
        app_id = created.json()["id"]

        assert client.patch(f"/api/v1/applications/{app_id}", json={"status": "offer"}, headers=other_h).status_code == 403
        for bad_patch in ({"company": None}, {"role_title": None}, {"status": None}, {"company": "   "}, {"role_title": "  "}):
            assert client.patch(f"/api/v1/applications/{app_id}", json=bad_patch, headers=owner_h).status_code == 422

        updated = client.patch(f"/api/v1/applications/{app_id}", json={"status": "interviewing"}, headers=owner_h)
        assert updated.status_code == 200 and updated.json()["status"] == "interviewing"
        assert len(client.get("/api/v1/applications?limit=1&offset=0", headers=owner_h).json()) == 1
        assert client.delete(f"/api/v1/applications/{app_id}", headers=owner_h).status_code == 204
