import math
import re
import threading
import uuid
import zlib
from collections import Counter
from typing import Any, Dict, List, Tuple
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    Fusion,
    FusionQuery,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    Prefetch,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)
from app.core.config import settings

_shared_client: AsyncQdrantClient | None = None
_client_lock = threading.Lock()
_initialized_collections: set[tuple[int, str]] = set()
_sparse_collections: set[tuple[int, str]] = set()
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9.+#/-]*")


def clear_collection_cache() -> None:
    _initialized_collections.clear()
    _sparse_collections.clear()


def _text_to_sparse_vector(text: str) -> SparseVector:
    """Encode text into a deterministic hashed sparse TF vector for Qdrant RRF."""
    tokens = _TOKEN_RE.findall((text or "").lower())
    counts: Dict[int, float] = {}
    for tok, freq in Counter(t for t in tokens if len(t) >= 2).items():
        idx = zlib.crc32(tok.encode("utf-8")) & 0x7FFFFFFF
        counts[idx] = counts.get(idx, 0.0) + (1.0 + math.log(freq))
    if not counts:
        return SparseVector(indices=[], values=[])
    ordered = sorted(counts.items())
    return SparseVector(
        indices=[idx for idx, _ in ordered],
        values=[val for _, val in ordered],
    )


def _get_shared_client() -> AsyncQdrantClient:
    """Returns a shared, long-lived Qdrant client to reuse connections across requests.

    Construction is serialized so concurrent first calls cannot create (and
    leak) duplicate clients. The critical section performs no I/O, so a
    threading lock is safe here.
    """
    global _shared_client
    with _client_lock:
        if _shared_client is None:
            if settings.QDRANT_URL:
                _shared_client = AsyncQdrantClient(
                    url=settings.QDRANT_URL,
                    api_key=settings.QDRANT_API_KEY,
                    check_compatibility=False,
                )
            elif settings.QDRANT_PATH:
                _shared_client = AsyncQdrantClient(path=settings.QDRANT_PATH)
            else:
                _shared_client = AsyncQdrantClient(
                    host=settings.QDRANT_HOST,
                    port=settings.QDRANT_PORT,
                    check_compatibility=False,
                )
        return _shared_client


async def close_client() -> None:
    """Closes the shared Qdrant client (called on app shutdown)."""
    global _shared_client
    _initialized_collections.clear()
    _sparse_collections.clear()
    if _shared_client is not None:
        await _shared_client.close()
        _shared_client = None

class VectorDBService:
    """
    Service layer interacting with Qdrant Vector Database asynchronously.
    Manages vector index initialization, point upserts, and similarity search queries.
    """
    def __init__(self):
        self.client = _get_shared_client()

    async def init_collection(self, collection_name: str = "resumes", size: int | None = None):
        """
        Creates the Qdrant collection if it does not already exist.
        Configured to use COSINE similarity.
        """
        vector_size = size if size is not None else settings.QDRANT_VECTOR_SIZE
        try:
            collections = (await self.client.get_collections()).collections
            exists = any(c.name == collection_name for c in collections)
            if not exists:
                await self.client.create_collection(
                    collection_name=collection_name,
                    vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
                    sparse_vectors_config={"sparse": SparseVectorParams()},
                )
            collection = await self.client.get_collection(collection_name)
            if exists:
                vectors_cfg = getattr(getattr(getattr(collection, "config", None), "params", None), "vectors", None)
                existing_size = getattr(vectors_cfg, "size", None)
                if existing_size is not None and existing_size != vector_size:
                    raise ValueError(
                        f"Qdrant collection '{collection_name}' has vector size {existing_size}, "
                        f"expected {vector_size} for the active embedding configuration."
                    )
            sparse_cfg = getattr(getattr(getattr(collection, "config", None), "params", None), "sparse_vectors", None)
            if (isinstance(sparse_cfg, dict) and "sparse" in sparse_cfg) or not exists:
                _sparse_collections.add((id(self.client), collection_name))
            if "resume_id" not in (collection.payload_schema or {}):
                await self.client.create_payload_index(
                    collection_name=collection_name,
                    field_name="resume_id",
                    field_schema=PayloadSchemaType.INTEGER,
                    wait=True,
                )
            _initialized_collections.add((id(self.client), collection_name))
        except ValueError:
            raise
        except Exception as e:
            raise Exception(f"Failed to check/create Qdrant collection: {str(e)}")

    async def upsert_chunks(
        self,
        chunks: List[Tuple[str, List[float]]],
        resume_id: int,
        metadata: Dict[str, Any],
        collection_name: str = "resumes"
    ):
        """
        Upserts multiple chunk vector points for a single resume asynchronously.
        Each point receives a UUID v4 ID and includes `resume_id` and `text` in its payload.

        Skips redundant collection checks once initialized for this client, while
        self-healing if upsert fails due to a missing collection.
        """
        cache_key = (id(self.client), collection_name)
        if cache_key not in _initialized_collections:
            await self.init_collection(collection_name)
        point_ids = [str(uuid.uuid4()) for _ in chunks]

        def _build_points(sparse_enabled: bool) -> List[PointStruct]:
            built: List[PointStruct] = []
            for point_id, (text, vector) in zip(point_ids, chunks):
                chunk_payload = {
                    **metadata,
                    "resume_id": resume_id,
                    "text": text,
                }
                point_vector: Any = (
                    {"": vector, "sparse": _text_to_sparse_vector(text)}
                    if sparse_enabled
                    else vector
                )
                built.append(
                    PointStruct(
                        id=point_id,
                        vector=point_vector,
                        payload=chunk_payload,
                    )
                )
            return built

        use_sparse = cache_key in _sparse_collections
        points = _build_points(use_sparse)
        try:
            await self.client.upsert(
                collection_name=collection_name,
                points=points
            )
            return point_ids
        except Exception as e:
            if cache_key in _initialized_collections:
                _initialized_collections.discard(cache_key)
                try:
                    await self.init_collection(collection_name)
                    refreshed_sparse = cache_key in _sparse_collections
                    if refreshed_sparse != use_sparse:
                        points = _build_points(refreshed_sparse)
                    await self.client.upsert(collection_name=collection_name, points=points)
                    return point_ids
                except Exception as retry_err:
                    raise Exception(f"Failed to upsert chunks to Qdrant: {str(retry_err)}") from retry_err
            raise Exception(f"Failed to upsert chunks to Qdrant: {str(e)}")

    async def delete_resume_points(
        self,
        resume_id: int,
        collection_name: str = "resumes",
        exclude_ids: set[str] | None = None,
    ):
        """
        Deletes all vector points belonging to a resume (e.g. to clean up
        orphaned points when the SQL transaction is rolled back after indexing).

        Scrolls through every page of matches (1000 per page) so resumes with
        more than 1000 chunks are fully removed.
        """
        point_ids: List[str] = []
        offset: Any = None
        while True:
            try:
                points, next_offset = await self.client.scroll(
                    collection_name=collection_name,
                    scroll_filter=Filter(
                        must=[
                            FieldCondition(
                                key="resume_id",
                                match=MatchValue(value=resume_id)
                            )
                        ]
                    ),
                    limit=1000,
                    offset=offset
                )
            except Exception as exc:
                msg = str(exc).lower()
                if getattr(exc, "status_code", None) == 404 or "not found" in msg or "doesn't exist" in msg:
                    return
                raise
            for p in points:
                if not exclude_ids or str(p.id) not in exclude_ids:
                    point_ids.append(p.id)
            if next_offset is None:
                break
            offset = next_offset

        if not point_ids:
            return
        try:
            await self.client.delete(
                collection_name=collection_name,
                points_selector=point_ids
            )
        except Exception as e:
            raise Exception(f"Failed to delete resume vectors from Qdrant: {str(e)}")

    async def search_resumes(
        self,
        query_vector: List[float],
        limit: int = 5,
        resume_id: int | None = None,
        collection_name: str = "resumes",
        query_text: str | None = None,
    ) -> List[Dict[str, Any]]:
        """
        Queries Qdrant asynchronously using hybrid dense+sparse RRF when supported,
        falling back cleanly to dense cosine similarity on legacy collections.
        """
        query_filter = None
        if resume_id is not None:
            query_filter = Filter(
                must=[
                    FieldCondition(
                        key="resume_id",
                        match=MatchValue(value=resume_id)
                    )
                ]
            )
        try:
            cache_key = (id(self.client), collection_name)
            sparse_vec = _text_to_sparse_vector(query_text) if query_text else None
            if (
                query_text
                and sparse_vec is not None
                and sparse_vec.indices
                and cache_key in _sparse_collections
            ):
                prefetch_limit = max(limit * 2, 10)
                results = await self.client.query_points(
                    collection_name=collection_name,
                    prefetch=[
                        Prefetch(query=query_vector, filter=query_filter, limit=prefetch_limit),
                        Prefetch(query=sparse_vec, using="sparse", filter=query_filter, limit=prefetch_limit),
                    ],
                    query=FusionQuery(fusion=Fusion.RRF),
                    limit=limit,
                    with_payload=True,
                )
            else:
                results = await self.client.query_points(
                    collection_name=collection_name,
                    query=query_vector,
                    query_filter=query_filter,
                    limit=limit,
                    with_payload=True,
                )
            return [
                {
                    "id": hit.id,
                    "score": hit.score,
                    "payload": hit.payload
                }
                for hit in results.points
            ]
        except Exception as e:
            raise Exception(f"Failed to search vectors in Qdrant: {str(e)}")
