"""Vector embedding model - represents document chunk embeddings"""

import uuid
from typing import TYPE_CHECKING

from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, Index, Integer, JSON, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.business import Business
    from app.models.knowledge_document import KnowledgeDocument


class VectorEmbedding(BaseModel):
    """
    Vector embedding model - represents a document chunk with its vector embedding.

    Each embedding belongs to exactly one business (tenant) and document.
    Used for RAG-based knowledge retrieval with pgvector similarity search.
    """

    __tablename__ = "vector_embeddings"
    __table_args__ = (
        Index("idx_vector_embeddings_tenant", "tenant_id"),
        Index("idx_vector_embeddings_document", "document_id"),
        # pgvector index - will be created in migration with specific parameters
    )

    # Tenant relationship
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    # Document relationship
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Chunk information
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)

    # Vector embedding (1536 dimensions for text-embedding-3-small)
    embedding: Mapped[list[float]] = mapped_column(Vector(1536), nullable=False)

    # Additional metadata.
    # NOTE: 'metadata' is reserved by SQLAlchemy declarative API.
    # Python attribute is extra_metadata; DB column remains 'metadata'.
    extra_metadata: Mapped[dict | None] = mapped_column(JSON, name="metadata")

    # Relationships
    business: Mapped["Business"] = relationship("Business")
    document: Mapped["KnowledgeDocument"] = relationship(
        "KnowledgeDocument", back_populates="embeddings"
    )

    def __repr__(self) -> str:
        return f"<VectorEmbedding(id={self.id}, document_id={self.document_id}, chunk_index={self.chunk_index})>"