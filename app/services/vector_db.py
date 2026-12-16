import threading
import uuid
from typing import List, Dict, Any, Tuple
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)
from app.core.config import settings

_shared_client: AsyncQdrantClient | None = None
_client_lock = threading.Lock()
_initialized_collections: set[tuple[int, str]] = set()


def clear_collection_cache() -> None:
    _initialized_collections.clear()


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
                    vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE)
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
        points = []
        for text, vector in chunks:
            chunk_payload = {
                **metadata,
                "resume_id": resume_id,
                "text": text
            }
            points.append(
                PointStruct(
                    id=str(uuid.uuid4()),
                    vector=vector,
                    payload=chunk_payload
                )
            )
        try:
            await self.client.upsert(
                collection_name=collection_name,
                points=points
            )
        except Exception as e:
            if cache_key in _initialized_collections:
                _initialized_collections.discard(cache_key)
                try:
                    await self.init_collection(collection_name)
                    await self.client.upsert(collection_name=collection_name, points=points)
                    return
                except Exception as retry_err:
                    raise Exception(f"Failed to upsert chunks to Qdrant: {str(retry_err)}") from retry_err
            raise Exception(f"Failed to upsert chunks to Qdrant: {str(e)}")

    async def delete_resume_points(
        self,
        resume_id: int,
        collection_name: str = "resumes"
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
            point_ids.extend(p.id for p in points)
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
        collection_name: str = "resumes"
    ) -> List[Dict[str, Any]]:
        """
        Queries Qdrant asynchronously for the closest semantic matches to the query vector.
        Optionally filters results by `resume_id` payload field.
        Returns a structured list containing matches, scores, and payloads.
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
            results = await self.client.query_points(
                collection_name=collection_name,
                query=query_vector,
                query_filter=query_filter,
                limit=limit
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
