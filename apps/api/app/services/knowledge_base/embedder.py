"""Embedding generation service using OpenAI API"""

import asyncio
import logging
import uuid
from typing import Any

import openai
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.knowledge_document import KnowledgeDocument
from app.models.vector_embedding import VectorEmbedding

logger = logging.getLogger(__name__)


class EmbeddingGenerationError(Exception):
    """Base exception for embedding generation errors"""

    pass


class OpenAIAPIError(EmbeddingGenerationError):
    """Raised when OpenAI API call fails"""

    pass


class EmbedderService:
    """
    Service for generating and storing vector embeddings using OpenAI API.

    Features:
    - Batch embedding generation to optimize API calls
    - Exponential backoff retry logic for API failures
    - Rate limit handling
    - Tenant-aware storage in vector_embeddings table
    """

    # Retry configuration
    MAX_RETRIES = 3
    BASE_RETRY_DELAY = 1.0  # seconds
    MAX_RETRY_DELAY = 60.0  # seconds

    # Batch configuration
    BATCH_SIZE = 100  # OpenAI supports up to 2048 inputs, we use conservative batch size

    def __init__(self, api_key: str | None = None):
        """
        Initialize embedder service.

        Args:
            api_key: OpenAI API key (defaults to settings.OPENAI_API_KEY)
        """
        self.api_key = api_key or settings.OPENAI_API_KEY

        if not self.api_key:
            raise ValueError("OpenAI API key is required")

        self.client = AsyncOpenAI(api_key=self.api_key)
        self.model = settings.OPENAI_EMBEDDING_MODEL
        self.dimension = settings.VECTOR_DIMENSION

    async def generate_embeddings_for_document(
        self,
        db: AsyncSession,
        document: KnowledgeDocument,
        chunks: list[dict],
    ) -> list[VectorEmbedding]:
        """
        Generate and store embeddings for all document chunks.

        Args:
            db: Database session
            document: KnowledgeDocument to generate embeddings for
            chunks: List of chunk dictionaries with 'text', 'index', and 'metadata'

        Returns:
            List of created VectorEmbedding objects

        Raises:
            EmbeddingGenerationError: If embedding generation fails after retries
        """
        if not chunks:
            logger.warning(f"No chunks provided for document {document.id}")
            return []

        logger.info(
            f"Generating embeddings for {len(chunks)} chunks of document {document.id}"
        )

        # Process chunks in batches
        all_embeddings = []

        for batch_start in range(0, len(chunks), self.BATCH_SIZE):
            batch_end = min(batch_start + self.BATCH_SIZE, len(chunks))
            batch_chunks = chunks[batch_start:batch_end]

            logger.info(
                f"Processing batch {batch_start // self.BATCH_SIZE + 1} "
                f"({len(batch_chunks)} chunks) for document {document.id}"
            )

            # Generate embeddings for batch
            batch_embeddings = await self._generate_batch_embeddings(
                texts=[chunk["text"] for chunk in batch_chunks]
            )

            # Create VectorEmbedding records
            for chunk, embedding in zip(batch_chunks, batch_embeddings):
                vector_embedding = VectorEmbedding(
                    tenant_id=document.tenant_id,
                    document_id=document.id,
                    chunk_text=chunk["text"],
                    chunk_index=chunk["index"],
                    embedding=embedding,
                    extra_metadata=chunk.get("metadata"),
                )
                db.add(vector_embedding)
                all_embeddings.append(vector_embedding)

            # Commit each batch so failures surface at the correct boundary
            await db.commit()

        logger.info(
            f"Successfully stored {len(all_embeddings)} embeddings for document {document.id}"
        )

        return all_embeddings

    async def _generate_batch_embeddings(
        self, texts: list[str], retry_count: int = 0
    ) -> list[list[float]]:
        """
        Generate embeddings for a batch of texts with retry logic.

        Args:
            texts: List of text strings to embed
            retry_count: Current retry attempt number

        Returns:
            List of embedding vectors (each is a list of floats)

        Raises:
            OpenAIAPIError: If API call fails after all retries
        """
        try:
            # Call OpenAI API
            response = await self.client.embeddings.create(
                model=self.model,
                input=texts,
                encoding_format="float",
            )

            # Extract embeddings from response
            embeddings = [item.embedding for item in response.data]

            # Validate dimensions
            for idx, embedding in enumerate(embeddings):
                if len(embedding) != self.dimension:
                    raise EmbeddingGenerationError(
                        f"Embedding {idx} has dimension {len(embedding)}, "
                        f"expected {self.dimension}"
                    )

            logger.debug(f"Generated {len(embeddings)} embeddings successfully")
            return embeddings

        except openai.RateLimitError as e:
            # Rate limit error - retry with exponential backoff
            if retry_count < self.MAX_RETRIES:
                delay = self._calculate_retry_delay(retry_count)
                logger.warning(
                    f"Rate limit hit, retrying in {delay:.2f}s "
                    f"(attempt {retry_count + 1}/{self.MAX_RETRIES})"
                )
                await asyncio.sleep(delay)
                return await self._generate_batch_embeddings(texts, retry_count + 1)
            else:
                logger.error(f"Rate limit error after {self.MAX_RETRIES} retries: {e}")
                raise OpenAIAPIError(f"Rate limit exceeded after {self.MAX_RETRIES} retries")

        except openai.APIConnectionError as e:
            # Connection error - must be caught BEFORE APIError (it is a subclass of APIError)
            if retry_count < self.MAX_RETRIES:
                delay = self._calculate_retry_delay(retry_count)
                logger.warning(
                    f"Connection error, retrying in {delay:.2f}s "
                    f"(attempt {retry_count + 1}/{self.MAX_RETRIES}): {e}"
                )
                await asyncio.sleep(delay)
                return await self._generate_batch_embeddings(texts, retry_count + 1)
            else:
                logger.error(f"Connection error after {self.MAX_RETRIES} retries: {e}")
                raise OpenAIAPIError(f"Connection error after {self.MAX_RETRIES} retries")

        except openai.APIError as e:
            # Generic API error - retry if the status code is retriable
            if retry_count < self.MAX_RETRIES and self._is_retriable_error(e):
                delay = self._calculate_retry_delay(retry_count)
                logger.warning(
                    f"API error, retrying in {delay:.2f}s "
                    f"(attempt {retry_count + 1}/{self.MAX_RETRIES}): {e}"
                )
                await asyncio.sleep(delay)
                return await self._generate_batch_embeddings(texts, retry_count + 1)
            else:
                logger.error(f"OpenAI API error after {retry_count} retries: {e}")
                raise OpenAIAPIError(f"OpenAI API error: {e}")

        except Exception as e:
            logger.error(f"Unexpected error generating embeddings: {e}")
            raise EmbeddingGenerationError(f"Failed to generate embeddings: {e}")

    def _calculate_retry_delay(self, retry_count: int) -> float:
        """
        Calculate exponential backoff delay for retry.

        Args:
            retry_count: Current retry attempt number (0-indexed)

        Returns:
            Delay in seconds
        """
        delay = self.BASE_RETRY_DELAY * (2 ** retry_count)
        return min(delay, self.MAX_RETRY_DELAY)

    def _is_retriable_error(self, error: openai.APIError) -> bool:
        """
        Determine if an API error is retriable.

        Args:
            error: OpenAI API error

        Returns:
            True if error is retriable, False otherwise
        """
        # Retry on 5xx server errors and specific 4xx errors
        if hasattr(error, "status_code"):
            status_code = error.status_code
            # Retry on server errors (5xx)
            if 500 <= status_code < 600:
                return True
            # Retry on specific client errors that might be transient
            if status_code in [408, 429]:  # Request timeout, too many requests
                return True

        return False

    async def generate_embedding(self, text: str) -> list[float]:
        """
        Generate a single embedding for a text string.

        Useful for query embeddings in retrieval.

        Args:
            text: Text to embed

        Returns:
            Embedding vector as list of floats

        Raises:
            EmbeddingGenerationError: If embedding generation fails
        """
        embeddings = await self._generate_batch_embeddings([text])
        return embeddings[0]
