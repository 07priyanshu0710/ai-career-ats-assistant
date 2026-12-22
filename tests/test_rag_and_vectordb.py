"""Chunking, embeddings providers, Qdrant hybrid/guard behavior, and RAG failure/history tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import PayloadSchemaType, PointStruct

from app.core.config import Settings, settings
from app.main import app
from app.services.chunker import chunk_text
from app.services.embeddings import EmbeddingsService
from app.services.rag import RAGService
from app.services.vector_db import VectorDBService, _initialized_collections, _sparse_collections
import uuid
from tests.helpers import register_and_login, upload_sample_resume


def test_chunk_text_boundaries():
    assert chunk_text("") == [] and chunk_text(None) == []
    assert chunk_text("Short text", chunk_size=100, chunk_overlap=10) == ["Short text"]

    long_para = "x" * 13536
    chunks = chunk_text(long_para, chunk_size=500, chunk_overlap=50)
    assert len(chunks) > 10 and all(len(c) <= 500 for c in chunks)
    assert len("".join(chunks)) >= len(long_para)

    multi = chunk_text("abcdefgh\n\nijklmnop", chunk_size=10, chunk_overlap=3)
    assert multi and all(len(c) <= 10 for c in multi)


@pytest.mark.asyncio
async def test_embeddings_providers_gemini_openrouter_and_fastembed():
    gemini_resp = MagicMock(status_code=200)
    gemini_resp.json.return_value = {"embedding": {"values": [0.1] * 768}}
    with patch("httpx.AsyncClient.post", return_value=gemini_resp):
        vec = await EmbeddingsService().generate_embedding("Python Developer")
    assert len(vec) == 768 and vec[0] == 0.1

    # OpenRouter batches and sorts out-of-order response indices
    or_resp = MagicMock(status_code=200)
    or_resp.json.return_value = {"data": [{"index": 1, "embedding": [0.2] * 384}, {"index": 0, "embedding": [0.1] * 384}]}
    with patch.object(settings, "EMBEDDING_PROVIDER", "openrouter"), \
         patch.object(settings, "OPENROUTER_API_KEY", "or-key"), \
         patch.object(settings, "OPENROUTER_EMBEDDING_DIMENSIONS", 384), \
         patch("httpx.AsyncClient.post", return_value=or_resp) as mock_post:
        vecs = await EmbeddingsService().generate_embeddings_batch(["one", "two"])
    mock_post.assert_called_once()
    assert vecs == [[0.1] * 384, [0.2] * 384]

    # FastEmbed runs locally without HTTP
    class _Vec:
        def __init__(self, vals):
            self._vals = vals
        def tolist(self):
            return list(self._vals)

    fake_model = MagicMock()
    fake_model.embed.return_value = [_Vec([0.3] * 384)]
    with patch.object(settings, "EMBEDDING_PROVIDER", "fastembed"), \
         patch("app.services.embeddings._get_fastembed_model", return_value=fake_model), \
         patch("httpx.AsyncClient.post") as mock_http:
        local_vecs = await EmbeddingsService().generate_embeddings_batch(["alpha"])
    mock_http.assert_not_called()
    assert len(local_vecs[0]) == 384 and local_vecs[0][0] == pytest.approx(0.3)


@pytest.mark.asyncio
async def test_qdrant_client_modes_and_init_guards():
    with patch.object(settings, "QDRANT_URL", "https://example.cloud.qdrant.io"), \
         patch.object(settings, "QDRANT_API_KEY", "secret"), \
         patch("app.services.vector_db._shared_client", None), \
         patch("app.services.vector_db.AsyncQdrantClient") as cls:
        VectorDBService()
        cls.assert_called_once_with(url="https://example.cloud.qdrant.io", api_key="secret", check_compatibility=False)

    with patch.object(settings, "QDRANT_URL", None), \
         patch.object(settings, "QDRANT_PATH", "./qdrant_data"), \
         patch("app.services.vector_db._shared_client", None), \
         patch("app.services.vector_db.AsyncQdrantClient") as cls:
        VectorDBService()
        cls.assert_called_once_with(path="./qdrant_data")

    # Payload index created on init; vector dimension mismatch rejected
    service = VectorDBService()
    service.client = AsyncMock()
    service.client.get_collections.return_value = SimpleNamespace(collections=[])
    service.client.get_collection.return_value = SimpleNamespace(payload_schema={})
    await service.init_collection("resumes", size=768)
    service.client.create_payload_index.assert_awaited_once_with(
        collection_name="resumes",
        field_name="resume_id",
        field_schema=PayloadSchemaType.INTEGER,
        wait=True,
    )

    service.client.get_collections.return_value = SimpleNamespace(collections=[SimpleNamespace(name="resumes")])
    service.client.get_collection.return_value = SimpleNamespace(
        config=SimpleNamespace(params=SimpleNamespace(vectors=SimpleNamespace(size=768))),
        payload_schema={"resume_id": {}},
    )
    with pytest.raises(ValueError, match="vector size 768, expected 384"):
        await service.init_collection("resumes", size=384)


@pytest.mark.asyncio
async def test_qdrant_hybrid_rrf_isolation_self_heal_and_sparse_retry():
    service = VectorDBService()
    service.client = AsyncQdrantClient(":memory:")

    # Self-heals missing collection on first upsert and isolates resume_id on filtered search
    with patch.object(settings, "QDRANT_VECTOR_SIZE", 4):
        await service.upsert_chunks(
            chunks=[
                ("Built SOC2 compliance controls and Pydantic v2 validators", [0.1, 0.2, 0.3, 0.4]),
                ("Managed frontend React dashboards", [0.9, 0.1, 0.0, 0.0]),
            ],
            resume_id=101,
            metadata={"candidate_name": "Alice"},
            collection_name="hybrid_test",
        )
        await service.upsert_chunks(
            chunks=[("Bob SOC2 auditor", [0.1, 0.2, 0.3, 0.4])],
            resume_id=202,
            metadata={"candidate_name": "Bob"},
            collection_name="hybrid_test",
        )
        hits = await service.search_resumes(
            query_vector=[0.1, 0.2, 0.3, 0.4],
            limit=5,
            resume_id=101,
            collection_name="hybrid_test",
            query_text="SOC2 Pydantic",
        )
    assert len(hits) == 2 and all(h["payload"]["resume_id"] == 101 for h in hits)
    assert "SOC2" in hits[0]["payload"]["text"]

    # Retry rebuilds points when init_collection flips sparse-vector mode
    fake_client = MagicMock()
    captured = []

    async def fake_upsert(collection_name, points):
        captured.append(points)
        if len(captured) == 1:
            raise RuntimeError("collection dropped")

    fake_client.upsert = AsyncMock(side_effect=fake_upsert)
    with patch("app.services.vector_db._get_shared_client", return_value=fake_client):
        vdb = VectorDBService()
        key = (id(fake_client), "resumes")
        _initialized_collections.add(key)
        _sparse_collections.discard(key)

        async def fake_init(collection_name="resumes", size=None):
            _initialized_collections.add(key)
            _sparse_collections.add(key)

        vdb.init_collection = AsyncMock(side_effect=fake_init)
        await vdb.upsert_chunks(chunks=[("Python backend", [0.1, 0.2, 0.3])], resume_id=42, metadata={})
    assert isinstance(captured[0][0].vector, list)
    assert isinstance(captured[1][0].vector, dict) and "sparse" in captured[1][0].vector
    assert captured[0][0].id == captured[1][0].id


@pytest.mark.asyncio
async def test_delete_resume_points_pagination_and_noops():
    service = VectorDBService()
    service.client = MagicMock()
    service.client.scroll = AsyncMock(side_effect=[
        ([PointStruct(id="a", vector=[0.1], payload={}), PointStruct(id="b", vector=[0.1], payload={})], "tok"),
        ([PointStruct(id="c", vector=[0.1], payload={})], None),
    ])
    service.client.delete = AsyncMock()
    await service.delete_resume_points(resume_id=1, collection_name="resumes")
    assert service.client.scroll.await_count == 2
    assert service.client.delete.call_args[1]["points_selector"] == ["a", "b", "c"]

    service.client.delete.reset_mock()
    service.client.scroll = AsyncMock(return_value=([], None))
    await service.delete_resume_points(resume_id=1, collection_name="resumes")
    service.client.delete.assert_not_called()

    service.client.scroll = AsyncMock(side_effect=ValueError("Collection resumes not found"))
    await service.delete_resume_points(resume_id=1, collection_name="resumes")


@pytest.mark.asyncio
async def test_rag_retrieval_history_no_hits_short_bypass_and_503():
    assert Settings.model_fields["RAG_SKIP_EMBEDDINGS_BELOW_CHARS"].default == 6000

    # Short resume skips embeddings & Qdrant
    with patch.object(settings, "RAG_SKIP_EMBEDDINGS_BELOW_CHARS", 5000), \
         patch("app.services.rag.EmbeddingsService") as mock_emb_cls, \
         patch("app.services.rag.VectorDBService") as mock_vdb_cls, \
         patch("app.services.rag.get_llm_provider") as mock_llm_fn:
        mock_emb = MagicMock(generate_embedding=AsyncMock())
        mock_emb_cls.return_value = mock_emb
        mock_vdb = MagicMock(search_resumes=AsyncMock())
        mock_vdb_cls.return_value = mock_vdb
        mock_llm_fn.return_value = AsyncMock(generate=AsyncMock(return_value="Direct answer."))
        assert await RAGService().answer_candidate_query("Exp?", resume_id=99, raw_text="5y Python") == "Direct answer."
        mock_emb.generate_embedding.assert_not_called()
        mock_vdb.search_resumes.assert_not_called()

    # Retrieval + multi-turn history + empty hits + LLM failure degradation
    with patch("app.services.rag.EmbeddingsService") as mock_emb_cls, \
         patch("app.services.rag.VectorDBService") as mock_vdb_cls, \
         patch("app.services.rag.get_llm_provider") as mock_llm_fn:
        mock_emb = MagicMock(generate_embedding=AsyncMock(return_value=[0.1] * 4))
        mock_emb_cls.return_value = mock_emb
        mock_vdb = MagicMock(search_resumes=AsyncMock(return_value=[{"id": 1, "score": 0.9, "payload": {"candidate_name": "A", "text": "SOC2"}}]))
        mock_vdb_cls.return_value = mock_vdb
        mock_llm = MagicMock(generate=AsyncMock(return_value="Details on SOC2."))
        mock_llm_fn.return_value = mock_llm

        ans = await RAGService().answer_candidate_query("More?", resume_id=7, history=[{"role": "user", "content": "SOC2?"}])
        assert ans == "Details on SOC2."
        assert "<conversation_history>" in mock_llm.generate.call_args[1]["prompt"]
        mock_emb.generate_embedding.assert_awaited_once_with("More?", task_type="RETRIEVAL_QUERY")

        mock_vdb.search_resumes = AsyncMock(return_value=[])
        assert await RAGService().answer_candidate_query("Missing?", resume_id=8) == "I cannot find the answer in the uploaded candidate profile."

        mock_vdb.search_resumes = AsyncMock(return_value=[{"id": 1, "score": 0.9, "payload": {"candidate_name": "A", "text": "SOC2"}}])
        mock_llm.generate = AsyncMock(side_effect=RuntimeError("LLM down"))
        assert "could not generate an answer" in await RAGService().answer_candidate_query("Fail?", resume_id=9)

    # Vector search failure surfaces HTTP 503 when short-resume bypass is disabled
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {register_and_login(client, f'rag503-{uuid.uuid4()}@example.com')}"}
        resume_id = upload_sample_resume(client, headers)
        with patch.object(settings, "RAG_SKIP_EMBEDDINGS_BELOW_CHARS", 0), \
             patch("app.services.rag.EmbeddingsService") as mock_emb_cls, \
             patch("app.services.rag.VectorDBService") as mock_vdb_cls, \
             patch("app.services.rag.get_llm_provider"):
            mock_emb_cls.return_value = MagicMock(generate_embedding=AsyncMock(return_value=[0.1] * 768))
            mock_vdb_cls.return_value = MagicMock(search_resumes=AsyncMock(side_effect=RuntimeError("Qdrant down")))
            assert client.post(f"/api/v1/resumes/{resume_id}/chat", json={"query": "Python?"}, headers=headers).status_code == 503
