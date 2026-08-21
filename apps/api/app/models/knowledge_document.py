"""Knowledge document model - represents business-specific documents"""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.business import Business
    from app.models.vector_embedding import VectorEmbedding


class KnowledgeDocument(BaseModel):
    """
    Knowledge document model - represents a document uploaded by a business.
    
    Each document belongs to exactly one business (tenant).
    Documents are chunked and embedded for RAG retrieval.
    """

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        Index("idx_knowledge_docs_tenant", "tenant_id"),
        Index("idx_knowledge_docs_status", "processing_status"),
    )

    # Tenant relationship
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    # Document information
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str | None] = mapped_column(String(50))
    file_size: Mapped[int | None] = mapped_column(Integer)

    # Processing status
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(50), default="pending", nullable=False
    )  # pending, processing, completed, failed

    # Relationships
    business: Mapped["Business"] = relationship("Business", back_populates="knowledge_documents")
    embeddings: Mapped[list["VectorEmbedding"]] = relationship(
        "VectorEmbedding", back_populates="document", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<KnowledgeDocument(id={self.id}, title={self.title}, status={self.processing_status})>"
