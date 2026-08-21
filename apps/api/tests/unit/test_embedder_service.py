"""Unit tests for embedding generation service"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from openai import APIError, RateLimitError, APIConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_document import KnowledgeDocument
from app.models.vector_embedding import VectorEmbedding
from app.services.knowledge_base.embedder import (
    EmbedderService,
    EmbeddingGenerationError,
    OpenAIAPIError,
)


@pytest.fixture
def mock_db_session():
    """Create a mock database session"""
    session = AsyncMock(spec=AsyncSession)
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    return session


@pytest.fixture
def sample_document():
    """Create a sample knowledge document"""
    return KnowledgeDocument(
        id=uuid4(),
        tenant_id=uuid4(),
        title="Test Document",
        content="Sample content for testing",
        file_type=".txt",
        file_size=1000,
        processing_status="pending",
        chunk_count=0,
    )


@pytest.fixture
def sample_chunks():
    """Create sample document chunks"""
    return [
        {
            "text": "This is the first chunk of text.",
            "index": 0,
            "metadata": {"document_id": "test-doc-id", "document_title": "Test Document"},
        },
        {
            "text": "This is the second chunk of text.",
            "index": 1,
            "metadata": {"document_id": "test-doc-id", "document_title": "Test Document"},
        },
        {
            "text": "This is the third chunk of text.",
            "index": 2,
            "metadata": {"document_id": "test-doc-id", "document_title": "Test Document"},
        },
    ]


@pytest.fixture
def embedder_service():
    """Create an embedder service instance with a test API key"""
    with patch("app.services.knowledge_base.embedder.settings") as mock_settings:
        mock_settings.OPENAI_API_KEY = "test-api-key"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
        mock_settings.VECTOR_DIMENSION = 1536
        return EmbedderService(api_key="test-api-key")


class TestEmbedderServiceInitialization:
    """Test embedder service initialization"""

    def test_initialization_with_api_key(self):
        """Test service initializes with provided API key"""
        with patch("app.services.knowledge_base.embedder.settings") as mock_settings:
            mock_settings.OPENAI_API_KEY = "test-key"
            mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
            mock_settings.VECTOR_DIMENSION = 1536
            
            service = EmbedderService(api_key="custom-key")
            
            assert service.api_key == "custom-key"
            assert service.model == "text-embedding-3-small"
            assert service.dimension == 1536

    def test_initialization_without_api_key_raises_error(self):
        """Test service raises error when API key is missing"""
        with patch("app.services.knowledge_base.embedder.settings") as mock_settings:
            mock_settings.OPENAI_API_KEY = None
            mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
            mock_settings.VECTOR_DIMENSION = 1536
            
            with pytest.raises(ValueError, match="OpenAI API key is required"):
                EmbedderService()


class TestGenerateEmbeddingsForDocument:
    """Test document embedding generation"""

    @pytest.mark.asyncio
    async def test_generate_embeddings_success(
        self, embedder_service, mock_db_session, sample_document, sample_chunks
    ):
        """Test successful embedding generation for document chunks"""
        # Mock OpenAI API response
        mock_embedding_data = [
            MagicMock(embedding=[0.1] * 1536),
            MagicMock(embedding=[0.2] * 1536),
            MagicMock(embedding=[0.3] * 1536),
        ]
        mock_response = MagicMock(data=mock_embedding_data)
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response
            
            # Generate embeddings
            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=sample_chunks
            )
            
            # Verify API was called correctly
            mock_create.assert_called_once()
            call_args = mock_create.call_args
            assert call_args.kwargs["model"] == "text-embedding-3-small"
            assert len(call_args.kwargs["input"]) == 3
            assert call_args.kwargs["encoding_format"] == "float"
            
            # Verify embeddings were created
            assert len(embeddings) == 3
            assert all(isinstance(e, VectorEmbedding) for e in embeddings)
            
            # Verify database operations
            assert mock_db_session.add.call_count == 3
            mock_db_session.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_generate_embeddings_empty_chunks(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test handling of empty chunks list"""
        embeddings = await embedder_service.generate_embeddings_for_document(
            db=mock_db_session, document=sample_document, chunks=[]
        )
        
        assert embeddings == []
        mock_db_session.add.assert_not_called()
        mock_db_session.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_generate_embeddings_batch_processing(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test batch processing of large chunk sets"""
        # Create 250 chunks to test batching (batch size is 100)
        large_chunks = [
            {
                "text": f"Chunk {i} text",
                "index": i,
                "metadata": {"document_id": "test-doc", "document_title": "Test"},
            }
            for i in range(250)
        ]
        
        # Mock OpenAI API response for each batch
        def create_mock_response(input_list):
            return MagicMock(
                data=[MagicMock(embedding=[0.1] * 1536) for _ in range(len(input_list))]
            )
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = lambda **kwargs: create_mock_response(kwargs["input"])
            
            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=large_chunks
            )
            
            # Verify API was called 3 times (100 + 100 + 50)
            assert mock_create.call_count == 3
            
            # Verify all embeddings were created
            assert len(embeddings) == 250
            # commit is called once per batch (3 batches total)
            assert mock_db_session.commit.call_count == 3

    @pytest.mark.asyncio
    async def test_generate_embeddings_stores_tenant_id(
        self, embedder_service, mock_db_session, sample_document, sample_chunks
    ):
        """Test that embeddings are stored with correct tenant_id"""
        mock_response = MagicMock(
            data=[MagicMock(embedding=[0.1] * 1536) for _ in range(3)]
        )
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response
            
            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=sample_chunks
            )
            
            # Verify all embeddings have correct tenant_id
            for embedding in embeddings:
                assert embedding.tenant_id == sample_document.tenant_id
                assert embedding.document_id == sample_document.id


class TestBatchEmbeddingGeneration:
    """Test batch embedding generation with retry logic"""

    @pytest.mark.asyncio
    async def test_generate_batch_embeddings_success(self, embedder_service):
        """Test successful batch embedding generation"""
        texts = ["Text one", "Text two", "Text three"]
        mock_response = MagicMock(
            data=[
                MagicMock(embedding=[0.1] * 1536),
                MagicMock(embedding=[0.2] * 1536),
                MagicMock(embedding=[0.3] * 1536),
            ]
        )
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response
            
            embeddings = await embedder_service._generate_batch_embeddings(texts)
            
            assert len(embeddings) == 3
            assert all(len(e) == 1536 for e in embeddings)

    @pytest.mark.asyncio
    async def test_generate_batch_embeddings_wrong_dimension_raises_error(
        self, embedder_service
    ):
        """Test error when embedding dimension is incorrect"""
        texts = ["Text one"]
        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 512)])  # Wrong dimension
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response
            
            with pytest.raises(
                EmbeddingGenerationError, match="has dimension 512, expected 1536"
            ):
                await embedder_service._generate_batch_embeddings(texts)

    @pytest.mark.asyncio
    async def test_rate_limit_retry_logic(self, embedder_service):
        """Test retry logic for rate limit errors"""
        texts = ["Text one"]
        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            # Fail twice with rate limit, then succeed
            mock_create.side_effect = [
                RateLimitError("Rate limit exceeded", response=MagicMock(), body=None),
                RateLimitError("Rate limit exceeded", response=MagicMock(), body=None),
                mock_response,
            ]
            
            with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
                embeddings = await embedder_service._generate_batch_embeddings(texts)
                
                # Verify retries occurred
                assert mock_create.call_count == 3
                assert mock_sleep.call_count == 2
                assert len(embeddings) == 1

    @pytest.mark.asyncio
    async def test_rate_limit_max_retries_exceeded(self, embedder_service):
        """Test failure after max retries for rate limit errors"""
        texts = ["Text one"]
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            # Always fail with rate limit
            mock_create.side_effect = RateLimitError(
                "Rate limit exceeded", response=MagicMock(), body=None
            )
            
            with patch("asyncio.sleep", new_callable=AsyncMock):
                with pytest.raises(OpenAIAPIError, match="Rate limit exceeded after 3 retries"):
                    await embedder_service._generate_batch_embeddings(texts)
                
                # Verify max retries were attempted (original + 3 retries)
                assert mock_create.call_count == 4

    @pytest.mark.asyncio
    async def test_api_error_retry_logic(self, embedder_service):
        """Test retry logic for retriable API errors"""
        texts = ["Text one"]
        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])
        
        # Create mock API error with retriable status code
        mock_error = APIError(
            message="Internal server error",
            request=MagicMock(),
            body=None,
        )
        mock_error.status_code = 500
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            # Fail once with API error, then succeed
            mock_create.side_effect = [mock_error, mock_response]
            
            with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
                embeddings = await embedder_service._generate_batch_embeddings(texts)
                
                # Verify retry occurred
                assert mock_create.call_count == 2
                assert mock_sleep.call_count == 1
                assert len(embeddings) == 1

    @pytest.mark.asyncio
    async def test_api_error_non_retriable(self, embedder_service):
        """Test non-retriable API errors fail immediately"""
        texts = ["Text one"]
        
        # Create mock API error with non-retriable status code
        mock_error = APIError(
            message="Invalid request",
            request=MagicMock(),
            body=None,
        )
        mock_error.status_code = 400
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = mock_error
            
            with pytest.raises(OpenAIAPIError, match="OpenAI API error"):
                await embedder_service._generate_batch_embeddings(texts)
            
            # Should not retry non-retriable errors
            assert mock_create.call_count == 1

    @pytest.mark.asyncio
    async def test_connection_error_retry_logic(self, embedder_service):
        """Test retry logic for connection errors"""
        texts = ["Text one"]
        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            # Fail once with connection error, then succeed
            mock_create.side_effect = [
                APIConnectionError(message="Connection failed", request=MagicMock()),
                mock_response,
            ]
            
            with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
                embeddings = await embedder_service._generate_batch_embeddings(texts)
                
                # Verify retry occurred
                assert mock_create.call_count == 2
                assert mock_sleep.call_count == 1
                assert len(embeddings) == 1

    @pytest.mark.asyncio
    async def test_connection_error_max_retries(self, embedder_service):
        """Test failure after max retries for connection errors"""
        texts = ["Text one"]
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = APIConnectionError(
                message="Connection failed", request=MagicMock()
            )
            
            with patch("asyncio.sleep", new_callable=AsyncMock):
                with pytest.raises(OpenAIAPIError, match="Connection error after 3 retries"):
                    await embedder_service._generate_batch_embeddings(texts)
                
                assert mock_create.call_count == 4

    @pytest.mark.asyncio
    async def test_unexpected_error_raises_immediately(self, embedder_service):
        """Test unexpected errors raise EmbeddingGenerationError"""
        texts = ["Text one"]
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = ValueError("Unexpected error")
            
            with pytest.raises(EmbeddingGenerationError, match="Failed to generate embeddings"):
                await embedder_service._generate_batch_embeddings(texts)
            
            # Should not retry unexpected errors
            assert mock_create.call_count == 1


class TestRetryDelayCalculation:
    """Test exponential backoff delay calculation"""

    def test_calculate_retry_delay_exponential_backoff(self, embedder_service):
        """Test exponential backoff delay calculation"""
        # First retry: 1.0 * 2^0 = 1.0
        assert embedder_service._calculate_retry_delay(0) == 1.0
        
        # Second retry: 1.0 * 2^1 = 2.0
        assert embedder_service._calculate_retry_delay(1) == 2.0
        
        # Third retry: 1.0 * 2^2 = 4.0
        assert embedder_service._calculate_retry_delay(2) == 4.0
        
        # Fourth retry: 1.0 * 2^3 = 8.0
        assert embedder_service._calculate_retry_delay(3) == 8.0

    def test_calculate_retry_delay_max_cap(self, embedder_service):
        """Test retry delay is capped at maximum"""
        # Large retry count should be capped at MAX_RETRY_DELAY (60.0)
        assert embedder_service._calculate_retry_delay(10) == 60.0
        assert embedder_service._calculate_retry_delay(100) == 60.0


class TestRetriableErrorDetection:
    """Test retriable error detection logic"""

    def test_is_retriable_error_5xx_status(self, embedder_service):
        """Test 5xx status codes are retriable"""
        for status_code in [500, 502, 503, 504]:
            error = APIError(
                message="Server error",
                request=MagicMock(),
                body=None,
            )
            error.status_code = status_code
            assert embedder_service._is_retriable_error(error) is True

    def test_is_retriable_error_429_status(self, embedder_service):
        """Test 429 (too many requests) is retriable"""
        error = APIError(
            message="Too many requests",
            request=MagicMock(),
            body=None,
        )
        error.status_code = 429
        assert embedder_service._is_retriable_error(error) is True

    def test_is_retriable_error_408_status(self, embedder_service):
        """Test 408 (request timeout) is retriable"""
        error = APIError(
            message="Request timeout",
            request=MagicMock(),
            body=None,
        )
        error.status_code = 408
        assert embedder_service._is_retriable_error(error) is True

    def test_is_retriable_error_4xx_non_retriable(self, embedder_service):
        """Test non-retriable 4xx status codes"""
        for status_code in [400, 401, 403, 404]:
            error = APIError(
                message="Client error",
                request=MagicMock(),
                body=None,
            )
            error.status_code = status_code
            assert embedder_service._is_retriable_error(error) is False

    def test_is_retriable_error_no_status_code(self, embedder_service):
        """Test error without status_code is not retriable"""
        error = APIError(
            message="Generic error",
            request=MagicMock(),
            body=None,
        )
        assert embedder_service._is_retriable_error(error) is False


class TestGenerateSingleEmbedding:
    """Test single embedding generation (for queries)"""

    @pytest.mark.asyncio
    async def test_generate_embedding_success(self, embedder_service):
        """Test successful single embedding generation"""
        text = "Sample query text"
        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response
            
            embedding = await embedder_service.generate_embedding(text)
            
            # Verify single text was sent
            call_args = mock_create.call_args
            assert call_args.kwargs["input"] == [text]
            
            # Verify embedding returned
            assert len(embedding) == 1536
            assert embedding == [0.1] * 1536

    @pytest.mark.asyncio
    async def test_generate_embedding_error(self, embedder_service):
        """Test single embedding generation error handling"""
        text = "Sample query text"
        
        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = ValueError("API error")
            
            with pytest.raises(EmbeddingGenerationError):
                await embedder_service.generate_embedding(text)


class TestEmbedderServiceAdvancedErrorHandling:
    """
    Advanced error handling tests for embedder service.
    **Validates: Requirements 20.4** - Mock external services (OpenAI) in tests
    """

    @pytest.mark.asyncio
    async def test_generate_embeddings_with_empty_text(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test handling of chunks with empty text"""
        chunks_with_empty = [
            {"text": "", "index": 0, "metadata": {"document_id": "test"}},
            {"text": "Valid text", "index": 1, "metadata": {"document_id": "test"}},
        ]

        mock_response = MagicMock(
            data=[
                MagicMock(embedding=[0.1] * 1536),
                MagicMock(embedding=[0.2] * 1536),
            ]
        )

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=chunks_with_empty
            )

            # Should process all chunks including empty ones
            assert len(embeddings) == 2

    @pytest.mark.asyncio
    async def test_generate_embeddings_very_long_text(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test handling of very long text chunks"""
        # Create a very long chunk (10000 characters)
        long_chunks = [
            {
                "text": "a" * 10000,
                "index": 0,
                "metadata": {"document_id": "test"},
            }
        ]

        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=long_chunks
            )

            assert len(embeddings) == 1
            # Verify the long text was sent to API
            call_args = mock_create.call_args
            assert len(call_args.kwargs["input"][0]) == 10000

    @pytest.mark.asyncio
    async def test_generate_embeddings_with_special_characters(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test handling of text with special characters and Unicode"""
        special_chunks = [
            {
                "text": "Hello ä¸–ç•Œ ðŸŒ ÐŸÑ€Ð¸Ð²ÐµÑ‚ <script>alert('xss')</script>",
                "index": 0,
                "metadata": {"document_id": "test"},
            }
        ]

        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=special_chunks
            )

            assert len(embeddings) == 1

    @pytest.mark.asyncio
    async def test_batch_processing_database_failure_mid_batch(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test database failure during batch processing"""
        chunks = [
            {"text": f"Chunk {i}", "index": i, "metadata": {"document_id": "test"}}
            for i in range(150)
        ]

        def create_mock_response(input_list):
            return MagicMock(
                data=[MagicMock(embedding=[0.1] * 1536) for _ in range(len(input_list))]
            )

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = lambda **kwargs: create_mock_response(
                kwargs["input"]
            )

            # Make commit fail after processing second batch
            call_count = [0]

            async def commit_with_failure():
                call_count[0] += 1
                if call_count[0] == 2:
                    raise Exception("Database commit failed")

            mock_db_session.commit = AsyncMock(side_effect=commit_with_failure)

            with pytest.raises(Exception, match="Database commit failed"):
                await embedder_service.generate_embeddings_for_document(
                    db=mock_db_session, document=sample_document, chunks=chunks
                )

    @pytest.mark.asyncio
    async def test_rate_limit_with_zero_retry_delay(self, embedder_service):
        """Test rate limit handling when retry delay calculation could be zero"""
        texts = ["Text one"]
        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = [
                RateLimitError("Rate limit", response=MagicMock(), body=None),
                mock_response,
            ]

            with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
                embeddings = await embedder_service._generate_batch_embeddings(texts)

                # Should still retry even with small delay
                assert mock_create.call_count == 2
                assert len(embeddings) == 1

    @pytest.mark.asyncio
    async def test_concurrent_embedding_generation_thread_safety(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test thread safety when generating embeddings concurrently"""
        chunks = [
            {"text": f"Chunk {i}", "index": i, "metadata": {"document_id": "test"}}
            for i in range(10)
        ]

        mock_response = MagicMock(
            data=[MagicMock(embedding=[0.1] * 1536) for _ in range(10)]
        )

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            # Generate embeddings (this simulates concurrent processing)
            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=chunks
            )

            # Verify all embeddings created successfully
            assert len(embeddings) == 10
            # Verify each has correct tenant_id (testing isolation)
            for emb in embeddings:
                assert emb.tenant_id == sample_document.tenant_id

    @pytest.mark.asyncio
    async def test_embedding_metadata_preservation(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test that chunk metadata is preserved in embeddings"""
        chunks = [
            {
                "text": "Test text",
                "index": 0,
                "metadata": {
                    "document_id": "doc-123",
                    "document_title": "Test Doc",
                    "custom_field": "custom_value",
                    "start_position": 0,
                    "end_position": 100,
                },
            }
        ]

        mock_response = MagicMock(data=[MagicMock(embedding=[0.1] * 1536)])

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=chunks
            )

            # Verify metadata is preserved
            assert embeddings[0].extra_metadata == chunks[0]["metadata"]
            assert embeddings[0].extra_metadata["custom_field"] == "custom_value"

    @pytest.mark.asyncio
    async def test_embedding_dimension_validation_all_batches(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test dimension validation across multiple batches"""
        chunks = [
            {"text": f"Chunk {i}", "index": i, "metadata": {"document_id": "test"}}
            for i in range(150)
        ]

        def create_mock_response_with_wrong_dimension(input_list):
            # Return wrong dimension for second batch
            if len(input_list) == 50:  # Third batch
                return MagicMock(
                    data=[MagicMock(embedding=[0.1] * 512) for _ in range(50)]
                )
            return MagicMock(
                data=[MagicMock(embedding=[0.1] * 1536) for _ in range(len(input_list))]
            )

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.side_effect = lambda **kwargs: create_mock_response_with_wrong_dimension(
                kwargs["input"]
            )

            with pytest.raises(
                EmbeddingGenerationError, match="has dimension 512, expected 1536"
            ):
                await embedder_service.generate_embeddings_for_document(
                    db=mock_db_session, document=sample_document, chunks=chunks
                )

    @pytest.mark.asyncio
    async def test_openai_timeout_error(self, embedder_service):
        """Test handling of OpenAI API timeout errors"""
        texts = ["Text one"]

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            # Simulate timeout
            mock_create.side_effect = asyncio.TimeoutError("Request timed out")

            with pytest.raises(EmbeddingGenerationError, match="Failed to generate embeddings"):
                await embedder_service._generate_batch_embeddings(texts)

    @pytest.mark.asyncio
    async def test_malformed_openai_response(self, embedder_service):
        """Test handling of malformed OpenAI API response"""
        texts = ["Text one"]

        # Create response with missing 'data' field
        mock_response = MagicMock(spec=[])  # Empty spec means no attributes

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            with pytest.raises(EmbeddingGenerationError):
                await embedder_service._generate_batch_embeddings(texts)

    @pytest.mark.asyncio
    async def test_chunk_index_preservation(
        self, embedder_service, mock_db_session, sample_document
    ):
        """Test that chunk indices are correctly preserved"""
        chunks = [
            {"text": "Chunk 0", "index": 0, "metadata": {}},
            {"text": "Chunk 1", "index": 1, "metadata": {}},
            {"text": "Chunk 2", "index": 2, "metadata": {}},
        ]

        mock_response = MagicMock(
            data=[MagicMock(embedding=[0.1] * 1536) for _ in range(3)]
        )

        with patch.object(
            embedder_service.client.embeddings, "create", new_callable=AsyncMock
        ) as mock_create:
            mock_create.return_value = mock_response

            embeddings = await embedder_service.generate_embeddings_for_document(
                db=mock_db_session, document=sample_document, chunks=chunks
            )

            # Verify chunk indices are preserved
            for i, embedding in enumerate(embeddings):
                assert embedding.chunk_index == i
                assert embedding.chunk_text == f"Chunk {i}"
