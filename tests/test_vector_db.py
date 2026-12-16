import pytest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch, MagicMock
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, PayloadSchemaType, VectorParams
from app.services.embeddings import EmbeddingsService
from app.services.vector_db import VectorDBService
from app.core.config import settings

@pytest.fixture
def memory_vector_db():
    """
    Returns a VectorDBService instance backed by Qdrant's in-memory async engine.
    Ensures zero external network dependencies during unit test execution.
    """
    service = VectorDBService()
    # Override client to use native in-memory async Qdrant instance
    service.client = AsyncQdrantClient(":memory:")
    return service


def test_qdrant_cloud_client_uses_url_and_api_key():
    with patch.object(settings, "QDRANT_URL", "https://example.cloud.qdrant.io"), \
         patch.object(settings, "QDRANT_API_KEY", "qdrant-secret"), \
         patch("app.services.vector_db._shared_client", None), \
         patch("app.services.vector_db.AsyncQdrantClient") as client_cls:
        VectorDBService()

    client_cls.assert_called_once_with(
        url="https://example.cloud.qdrant.io",
        api_key="qdrant-secret",
        check_compatibility=False,
    )


def test_qdrant_local_path_client_uses_embedded_storage():
    with patch.object(settings, "QDRANT_URL", None), \
         patch.object(settings, "QDRANT_PATH", "./qdrant_data"), \
         patch("app.services.vector_db._shared_client", None), \
         patch("app.services.vector_db.AsyncQdrantClient") as client_cls:
        VectorDBService()

    client_cls.assert_called_once_with(path="./qdrant_data")

@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_embeddings_service_generation(mock_post):
    # Mock successful HTTP REST response from Gemini Embeddings endpoint
    mock_response = MagicMock()
    mock_response.status_code = 200
    # Return a dummy 768-dimensional float vector
    mock_vector = [0.1] * 768
    mock_response.json.return_value = {
        "embedding": {
            "values": mock_vector
        }
    }
    mock_post.return_value = mock_response

    service = EmbeddingsService()
    vector = await service.generate_embedding("Python Developer")

    assert len(vector) == 768
    assert vector[0] == 0.1
    assert vector[-1] == 0.1
    mock_post.assert_called_once()

@pytest.mark.asyncio
async def test_qdrant_collection_init(memory_vector_db):
    service = memory_vector_db
    
    # 1. Initialize collection asynchronously
    await service.init_collection("test_resumes", size=768)
    
    # Verify collection exists in memory database
    collections = (await service.client.get_collections()).collections
    assert any(c.name == "test_resumes" for c in collections)


@pytest.mark.asyncio
async def test_qdrant_collection_init_creates_resume_id_payload_index():
    service = VectorDBService()
    service.client = AsyncMock()
    service.client.get_collections.return_value = SimpleNamespace(collections=[])
    service.client.get_collection.return_value = SimpleNamespace(payload_schema={})

    await service.init_collection("test_resumes", size=768)

    service.client.create_payload_index.assert_awaited_once_with(
        collection_name="test_resumes",
        field_name="resume_id",
        field_schema=PayloadSchemaType.INTEGER,
        wait=True,
    )

@pytest.mark.asyncio
async def test_qdrant_upsert_and_search(memory_vector_db):
    service = memory_vector_db
    await service.init_collection("test_resumes", size=768)

    # 1. Upsert points asynchronously
    resume_vector = [0.5] * 768
    metadata = {"name": "Alice Developer", "email": "alice@example.com"}
    await service.upsert_chunks(
        chunks=[("Alice Developer resume content", resume_vector)],
        resume_id=101,
        metadata=metadata,
        collection_name="test_resumes"
    )

    # 2. Search query vector asynchronously
    query_vector = [0.5] * 768
    results = await service.search_resumes(query_vector=query_vector, limit=2, collection_name="test_resumes")

    # Assert search yields correct payload details, and high score
    assert len(results) == 1
    assert results[0]["payload"]["name"] == "Alice Developer"
    assert results[0]["payload"]["resume_id"] == 101
    # Cosine similarity of identical vectors should be extremely close to 1.0
    assert results[0]["score"] > 0.99

@pytest.mark.asyncio
async def test_qdrant_upsert_chunks_and_filtered_search(memory_vector_db):
    service = memory_vector_db
    await service.init_collection("test_resumes", size=768)

    # Upsert chunks for resume 1
    chunks_1 = [
        ("Alice chunk 1: Python FastAPI experience", [0.5] * 768),
        ("Alice chunk 2: SQL and Docker expertise", [0.4] * 768),
    ]
    await service.upsert_chunks(
        chunks=chunks_1,
        resume_id=101,
        metadata={"candidate_name": "Alice Developer"},
        collection_name="test_resumes"
    )

    # Upsert chunks for resume 2
    chunks_2 = [
        ("Bob chunk 1: React and Frontend experience", [0.9] * 768),
    ]
    await service.upsert_chunks(
        chunks=chunks_2,
        resume_id=202,
        metadata={"candidate_name": "Bob Frontend"},
        collection_name="test_resumes"
    )

    # Search with resume_id filter = 101
    query_vector = [0.5] * 768
    results_filtered = await service.search_resumes(
        query_vector=query_vector,
        limit=5,
        resume_id=101,
        collection_name="test_resumes"
    )

    assert len(results_filtered) == 2
    for item in results_filtered:
        assert item["payload"]["resume_id"] == 101
        assert item["payload"]["candidate_name"] == "Alice Developer"

    # Search with resume_id filter = 202
    results_bob = await service.search_resumes(
        query_vector=query_vector,
        limit=5,
        resume_id=202,
        collection_name="test_resumes"
    )

    assert len(results_bob) == 1
    assert results_bob[0]["payload"]["resume_id"] == 202
    assert results_bob[0]["payload"]["candidate_name"] == "Bob Frontend"


@pytest.mark.asyncio
async def test_delete_resume_points_paginates(memory_vector_db):
    """
    delete_resume_points must follow scroll pages past the first 1000 points,
    otherwise multi-chunk resumes (>1000 chunks) leave orphaned vectors.
    """
    from unittest.mock import AsyncMock
    from qdrant_client.models import PointStruct

    service = memory_vector_db
    vector = [0.1] * 768
    pages = [
        (
            [PointStruct(id="a", vector=vector, payload={}),
             PointStruct(id="b", vector=vector, payload={})],
            "next-page-token",
        ),
        (
            [PointStruct(id="c", vector=vector, payload={})],
            None,
        ),
    ]
    service.client.scroll = AsyncMock(side_effect=pages)
    service.client.delete = AsyncMock()

    await service.delete_resume_points(resume_id=1, collection_name="test_resumes")

    assert service.client.scroll.await_count == 2
    deleted = service.client.delete.call_args[1]["points_selector"]
    assert deleted == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_delete_resume_points_no_points_skips_delete(memory_vector_db):
    """When a resume has no vector points, delete must not be called."""
    from unittest.mock import AsyncMock

    service = memory_vector_db
    service.client.scroll = AsyncMock(return_value=([], None))
    service.client.delete = AsyncMock()

    await service.delete_resume_points(resume_id=1, collection_name="test_resumes")

    service.client.delete.assert_not_called()


@pytest.mark.asyncio
async def test_upsert_chunks_self_heals_collection_creation(memory_vector_db):
    """
    upsert_chunks must ensure the collection exists before writing
    (init_collection is idempotent), so a Qdrant outage at app startup
    is retried on the first upload instead of failing forever.
    """
    service = memory_vector_db

    await service.upsert_chunks(
        chunks=[("Alice resume content", [0.1] * 768)],
        resume_id=1,
        metadata={"candidate_name": "Alice"},
        collection_name="self_heal_resumes",
    )

    collections = (await service.client.get_collections()).collections
    assert any(c.name == "self_heal_resumes" for c in collections)


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_openrouter_embeddings_batches_chunks_into_single_request(mock_post):
    mock_response = MagicMock()
    mock_response.status_code = 200
    # Deliberately return index 1 before index 0 to verify sorting
    mock_response.json.return_value = {
        "data": [
            {"index": 1, "embedding": [0.2] * 384},
            {"index": 0, "embedding": [0.1] * 384},
        ]
    }
    mock_post.return_value = mock_response

    with patch.object(settings, "MOCK_AI", False), \
         patch.object(settings, "EMBEDDING_PROVIDER", "openrouter"), \
         patch.object(settings, "OPENROUTER_API_KEY", "or-key"), \
         patch.object(settings, "OPENROUTER_EMBEDDING_MODEL", "nvidia/nemotron-3.5-embed-1b:free"), \
         patch.object(settings, "OPENROUTER_EMBEDDING_DIMENSIONS", 384):
        service = EmbeddingsService()
        vectors = await service.generate_embeddings_batch(["chunk one", "chunk two"])

    mock_post.assert_called_once()
    called_url = mock_post.call_args[0][0]
    assert called_url == "https://openrouter.ai/api/v1/embeddings"
    payload = mock_post.call_args[1]["json"]
    assert payload["input"] == ["chunk one", "chunk two"]
    assert payload["dimensions"] == 384
    assert vectors[0] == [0.1] * 384
    assert vectors[1] == [0.2] * 384


@pytest.mark.asyncio
async def test_fastembed_embeddings_runs_locally_without_http():
    class _FakeVec:
        def __init__(self, vals):
            self._vals = vals

        def tolist(self):
            return list(self._vals)

    fake_model = MagicMock()
    fake_model.embed.return_value = [_FakeVec([0.3] * 384), _FakeVec([0.4] * 384)]

    with patch.object(settings, "MOCK_AI", False), \
         patch.object(settings, "EMBEDDING_PROVIDER", "fastembed"), \
         patch("app.services.embeddings._get_fastembed_model", return_value=fake_model):
        service = EmbeddingsService()
        vectors = await service.generate_embeddings_batch(["alpha", "beta"])

    assert len(vectors) == 2
    assert len(vectors[0]) == 384
    assert vectors[0][0] == pytest.approx(0.3)
    assert vectors[1][0] == pytest.approx(0.4)
