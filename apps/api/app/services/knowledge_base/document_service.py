"""Knowledge document service - handles document database operations"""

import logging
import uuid
from typing import Optional

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_document import KnowledgeDocument

logger = logging.getLogger(__name__)


class DocumentService:
    """Service for knowledge document database operations"""

    def __init__(self, db: AsyncSession):
        """
        Initialize document service.
        
        Args:
            db: Database session
        """
        self.db = db

    async def get_document_by_id(
        self, document_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[KnowledgeDocument]:
        """
        Get document by ID with tenant isolation.
        
        Args:
            document_id: Document UUID
            tenant_id: Business tenant ID
            
        Returns:
            KnowledgeDocument if found, None otherwise
        """
        result = await self.db.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id == document_id,
                KnowledgeDocument.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_documents(
        self,
        tenant_id: uuid.UUID,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[KnowledgeDocument], int]:
        """
        List documents for a tenant with pagination.
        
        Args:
            tenant_id: Business tenant ID
            page: Page number (1-indexed)
            page_size: Number of documents per page
            
        Returns:
            Tuple of (documents list, total count)
        """
        # Get total count
        count_result = await self.db.execute(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.tenant_id == tenant_id
            )
        )
        total = count_result.scalar() or 0

        # Get paginated documents
        offset = (page - 1) * page_size
        result = await self.db.execute(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.tenant_id == tenant_id)
            .order_by(KnowledgeDocument.created_at.desc())
            .offset(offset)
            .limit(page_size)
        )
        documents = result.scalars().all()

        return list(documents), total

    async def delete_document(
        self, document_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> bool:
        """
        Delete a document with tenant isolation.
        
        Args:
            document_id: Document UUID
            tenant_id: Business tenant ID
            
        Returns:
            True if document was deleted, False if not found
        """
        document = await self.get_document_by_id(document_id, tenant_id)
        
        if not document:
            return False

        await self.db.delete(document)
        await self.db.commit()

        logger.info(f"Document deleted: id={document_id}, tenant_id={tenant_id}")
        return True

    async def update_document_status(
        self,
        document_id: uuid.UUID,
        status: str,
        chunk_count: Optional[int] = None,
    ) -> Optional[KnowledgeDocument]:
        """
        Update document processing status and chunk count.
        
        Args:
            document_id: Document UUID
            status: New processing status
            chunk_count: Optional chunk count to update
            
        Returns:
            Updated document if found, None otherwise
        """
        result = await self.db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.id == document_id)
        )
        document = result.scalar_one_or_none()

        if not document:
            return None

        document.processing_status = status
        if chunk_count is not None:
            document.chunk_count = chunk_count

        await self.db.commit()
        await self.db.refresh(document)

        logger.info(
            f"Document status updated: id={document_id}, status={status}, "
            f"chunk_count={chunk_count}"
        )
        return document
