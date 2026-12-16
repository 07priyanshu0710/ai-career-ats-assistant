import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from app.services.chunker import chunk_text
from app.services.rag import RAGService

def test_chunk_text_basic():
    # Test simple character splitting
    text = "Hello world paragraph one.\n\nParagraph two is here.\n\nParagraph three."
    chunks = chunk_text(text, chunk_size=30, chunk_overlap=5)
    
    assert len(chunks) > 0
    # Every chunk should contain some text
    for chunk in chunks:
        assert len(chunk) > 0
        
def test_chunk_text_empty():
    assert chunk_text("") == []
    assert chunk_text(None) == []

def test_chunk_text_small():
    text = "Short text"
    chunks = chunk_text(text, chunk_size=100, chunk_overlap=10)
    assert chunks == ["Short text"]

@pytest.mark.asyncio
@patch("app.services.rag.EmbeddingsService")
@patch("app.services.rag.VectorDBService")
@patch("app.services.rag.get_llm_provider")
async def test_rag_service_success(mock_get_llm, mock_vector_db_cls, mock_embeddings_cls):
    # Mock Embeddings Service
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embedding = AsyncMock(return_value=[0.1] * 768)
    mock_embeddings_cls.return_value = mock_embeddings
    
    # Mock Vector DB Service
    mock_vector_db = MagicMock()
    mock_vector_db.search_resumes = AsyncMock(return_value=[
        {
            "id": 1,
            "score": 0.85,
            "payload": {
                "candidate_name": "Alice Vance",
                "text": "Alice is a database expert."
            }
        }
    ])
    mock_vector_db_cls.return_value = mock_vector_db
    
    # Mock LLM Provider
    mock_llm = MagicMock()
    mock_llm.generate = AsyncMock(return_value="Alice Vance has database experience.")
    mock_get_llm.return_value = mock_llm
    
    # Instantiate RAGService
    service = RAGService()
    
    # Run query with resume_id filter
    response = await service.answer_candidate_query("Does Alice know databases?", resume_id=42)
    
    assert response == "Alice Vance has database experience."
    mock_embeddings.generate_embedding.assert_called_once_with(
        "Does Alice know databases?",
        task_type="RETRIEVAL_QUERY"
    )
    mock_vector_db.search_resumes.assert_called_once_with(
        query_vector=[0.1] * 768,
        limit=3,
        resume_id=42
    )
    mock_llm.generate.assert_called_once()
    
    # Check that context block and career advisor system prompt were used
    called_kwargs = mock_llm.generate.call_args[1]
    assert "<context>" in called_kwargs["prompt"]
    assert "Alice is a database expert." in called_kwargs["prompt"]
    assert "Does Alice know databases?" in called_kwargs["prompt"]
    assert "career advisor" in called_kwargs["system_prompt"]

@pytest.mark.asyncio
@patch("app.services.rag.EmbeddingsService")
@patch("app.services.rag.VectorDBService")
@patch("app.services.rag.get_llm_provider")
async def test_rag_service_no_hits(mock_get_llm, mock_vector_db_cls, mock_embeddings_cls):
    # Mock Embeddings Service
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embedding = AsyncMock(return_value=[0.1] * 768)
    mock_embeddings_cls.return_value = mock_embeddings
    
    # Mock Vector DB Service with no hits
    mock_vector_db = MagicMock()
    mock_vector_db.search_resumes = AsyncMock(return_value=[])
    mock_vector_db_cls.return_value = mock_vector_db
    
    # Instantiate RAGService
    service = RAGService()
    
    # Run query
    response = await service.answer_candidate_query("What can I improve?", resume_id=42)
    
    assert response == "I cannot find the answer in the uploaded candidate profile."
    mock_vector_db.search_resumes.assert_called_once()


@pytest.mark.asyncio
@patch("app.services.rag.EmbeddingsService")
@patch("app.services.rag.VectorDBService")
@patch("app.services.rag.get_llm_provider")
async def test_rag_service_llm_failure_fallback(mock_get_llm, mock_vector_db_cls, mock_embeddings_cls):
    """When the LLM call fails, RAG degrades gracefully instead of raising."""
    mock_embeddings = MagicMock()
    mock_embeddings.generate_embedding = AsyncMock(return_value=[0.1] * 768)
    mock_embeddings_cls.return_value = mock_embeddings

    mock_vector_db = MagicMock()
    mock_vector_db.search_resumes = AsyncMock(return_value=[
        {
            "id": 1,
            "score": 0.85,
            "payload": {"candidate_name": "Alice Vance", "text": "Alice is a database expert."}
        }
    ])
    mock_vector_db_cls.return_value = mock_vector_db

    mock_llm = MagicMock()
    mock_llm.generate = AsyncMock(side_effect=RuntimeError("LLM provider down"))
    mock_get_llm.return_value = mock_llm

    service = RAGService()
    response = await service.answer_candidate_query("Does Alice know databases?", resume_id=42)

    assert "could not generate an answer" in response


@pytest.mark.asyncio
@patch("app.services.rag.EmbeddingsService")
@patch("app.services.rag.VectorDBService")
@patch("app.services.rag.get_llm_provider")
async def test_rag_service_mock_mode_uses_mock_provider(mock_get_llm, mock_vector_db_cls, mock_embeddings_cls):
    """
    Mock mode is centralized in the provider factory: RAG asks the factory and
    receives the offline MockProvider, which answers without any live API.
    """
    from app.core.ai.providers.mock import MockProvider

    mock_embeddings = MagicMock()
    mock_embeddings.generate_embedding = AsyncMock(return_value=[0.1] * 768)
    mock_embeddings_cls.return_value = mock_embeddings

    mock_vector_db = MagicMock()
    mock_vector_db.search_resumes = AsyncMock(return_value=[
        {
            "id": 1,
            "score": 0.85,
            "payload": {"candidate_name": "Alice Vance", "text": "Alice is a database expert."}
        }
    ])
    mock_vector_db_cls.return_value = mock_vector_db

    mock_get_llm.return_value = MockProvider()

    service = RAGService()
    response = await service.answer_candidate_query("Does Alice know databases?", resume_id=42)

    assert "Mock response" in response
    mock_get_llm.assert_called_once()

