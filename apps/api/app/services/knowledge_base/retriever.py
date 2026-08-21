"""RAG retrieval service using pgvector similarity search"""

import logging
import uuid
from typing import Any

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.vector_embedding import VectorEmbedding
from app.models.knowledge_document import KnowledgeDocument
from app.services.knowledge_base.embedder import EmbedderService

logger = logging.getLogger(__name__)


class RetrievalResult:
    """
    Represents a single retrieval result with context and metadata.
    
    Attributes:
        chunk_text: The text content of the retrieved chunk
        similarity_score: Cosine similarity score (0-1, higher is better)
        document_title: Title of the source document
        document_id: UUID of the source document
        chunk_index: Index of the chunk within the document
        metadata: Additional metadata associated with the chunk
    """

    def __init__(
        self,
        chunk_text: str,
        similarity_score: float,
        document_title: str,
        document_id: uuid.UUID,
        chunk_index: int,
        metadata: dict | None = None,
    ):
        self.chunk_text = chunk_text
        self.similarity_score = similarity_score
        self.document_title = document_title
        self.document_id = document_id
        self.chunk_index = chunk_index
        self.metadata = metadata or {}

    def to_dict(self) -> dict:
        """Convert result to dictionary for API responses"""
        return {
            "chunk_text": self.chunk_text,
            "similarity_score": self.similarity_score,
            "document_title": self.document_title,
            "document_id": str(self.document_id),
            "chunk_index": self.chunk_index,
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"<RetrievalResult(document={self.document_title}, "
            f"score={self.similarity_score:.3f}, chunk={self.chunk_index})>"
        )


class RetrieverService:
    """
    Service for performing RAG-based knowledge retrieval using pgvector.
    
    Features:
    - Tenant-isolated similarity search using cosine distance
    - Configurable top-K results and similarity threshold
    - Query embedding generation
    - Results ranked by similarity score
    """

    def __init__(
        self,
        embedder: EmbedderService | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
    ):
        """
        Initialize retriever service.
        
        Args:
            embedder: EmbedderService instance (creates new one if not provided)
            top_k: Maximum number of results to return (defaults to settings.VECTOR_TOP_K)
            similarity_threshold: Minimum similarity score (defaults to settings.VECTOR_SIMILARITY_THRESHOLD)
        """
        self.embedder = embedder or EmbedderService()
        self.top_k = top_k or settings.VECTOR_TOP_K
        self.similarity_threshold = similarity_threshold or settings.VECTOR_SIMILARITY_THRESHOLD

    async def retrieve(
        self,
        db: AsyncSession,
        tenant_id: uuid.UUID,
        query: str,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
    ) -> list[RetrievalResult]:
        """
        Retrieve relevant knowledge chunks for a query using vector similarity search.
        
        This method:
        1. Generates embedding for the query text
        2. Performs cosine similarity search in pgvector
        3. Filters by tenant_id for multi-tenancy isolation
        4. Returns top-K results above similarity threshold
        
        Args:
            db: Database session
            tenant_id: UUID of the business/tenant to search within
            query: Query text to search for
            top_k: Maximum number of results (overrides instance default)
            similarity_threshold: Minimum similarity score (overrides instance default)
            
        Returns:
            List of RetrievalResult objects, sorted by similarity score (descending)
            Returns empty list if no results meet the threshold
            
        Raises:
            EmbeddingGenerationError: If query embedding generation fails
        """
        # Use provided parameters or instance defaults
        k = top_k if top_k is not None else self.top_k
        threshold = (
            similarity_threshold
            if similarity_threshold is not None
            else self.similarity_threshold
        )

        logger.info(
            f"Retrieving knowledge for tenant {tenant_id} with query: '{query[:50]}...' "
            f"(top_k={k}, threshold={threshold})"
        )

        # Generate embedding for query
        query_embedding = await self.embedder.generate_embedding(query)
        logger.debug(f"Generated query embedding with dimension {len(query_embedding)}")

        # Perform similarity search with tenant filtering
        # Using cosine distance: 1 - (A · B) / (||A|| × ||B||)
        # pgvector's <=> operator computes cosine distance (0 = identical, 2 = opposite)
        # We convert to similarity: 1 - (distance / 2) for 0-1 scale where higher is better
        
        # Build query with join to get document title
        stmt = (
            select(
                VectorEmbedding.chunk_text,
                VectorEmbedding.chunk_index,
                VectorEmbedding.document_id,
                VectorEmbedding.extra_metadata,
                KnowledgeDocument.title.label("document_title"),
                # Calculate cosine similarity (1 - distance)
                # pgvector cosine distance is in range [0, 2]
                # we normalize to [0, 1] where 1 is perfect match
                (1 - VectorEmbedding.embedding.cosine_distance(query_embedding)).label(
                    "similarity"
                ),
            )
            .join(
                KnowledgeDocument,
                VectorEmbedding.document_id == KnowledgeDocument.id,
            )
            .where(VectorEmbedding.tenant_id == tenant_id)
            .where(KnowledgeDocument.processing_status == "completed")
            .order_by((1 - VectorEmbedding.embedding.cosine_distance(query_embedding)).desc())
            .limit(k)
        )

        result = await db.execute(stmt)
        rows = result.all()

        logger.debug(f"Retrieved {len(rows)} raw results from database")

        # Filter by similarity threshold and create RetrievalResult objects
        results = []
        for row in rows:
            similarity = float(row.similarity)
            
            # Apply threshold filter
            if similarity < threshold:
                logger.debug(
                    f"Filtering out result with similarity {similarity:.3f} "
                    f"(below threshold {threshold})"
                )
                continue

            result_obj = RetrievalResult(
                chunk_text=row.chunk_text,
                similarity_score=similarity,
                document_title=row.document_title,
                document_id=row.document_id,
                chunk_index=row.chunk_index,
                metadata=row.extra_metadata,
            )
            results.append(result_obj)

        logger.info(
            f"Retrieved {len(results)} results above threshold {threshold} for tenant {tenant_id}"
        )

        return results

    async def format_context_for_ai(
        self,
        results: list[RetrievalResult],
        max_chunks: int | None = None,
    ) -> str:
        """
        Format retrieval results into context string for AI injection.
        
        Creates a formatted string with numbered chunks suitable for
        inclusion in AI prompts.
        
        Args:
            results: List of RetrievalResult objects
            max_chunks: Maximum number of chunks to include (defaults to all)
            
        Returns:
            Formatted context string with numbered chunks
            Returns empty string if no results
        """
        if not results:
            return ""

        chunks_to_include = results[: max_chunks] if max_chunks else results

        # Build formatted context
        context_parts = ["=== Relevant Knowledge ===\n"]

        for idx, result in enumerate(chunks_to_include, start=1):
            context_parts.append(
                f"[{idx}] Source: {result.document_title} "
                f"(relevance: {result.similarity_score:.2f})\n"
                f"{result.chunk_text}\n"
            )

        context = "\n".join(context_parts)
        
        logger.debug(
            f"Formatted {len(chunks_to_include)} chunks into context "
            f"({len(context)} characters)"
        )

        return context


