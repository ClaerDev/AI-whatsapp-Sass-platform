"""Conversation service layer for managing customer interactions"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation
from app.models.message import Message


class ConversationService:
    """
    Service layer for conversation management.
    
    Handles conversation creation, retrieval, status updates, and ensures
    multi-tenancy isolation by filtering all queries by tenant_id.
    
    Implements business logic for:
    - Creating new conversations with duplicate prevention
    - Retrieving conversations with tenant filtering
    - Listing conversations with status filtering
    - Updating conversation status (active, waiting_for_human, resolved, archived)
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_conversation(
        self,
        tenant_id: uuid.UUID,
        customer_phone: str,
        customer_name: Optional[str] = None,
    ) -> Conversation:
        """
        Create a new conversation for a customer.
        
        Prevents duplicate active conversations for the same customer and tenant.
        If an active conversation already exists, returns the existing conversation.
        
        Args:
            tenant_id: UUID of the business (tenant)
            customer_phone: Customer's phone number (E.164 format recommended)
            customer_name: Optional customer name
        
        Returns:
            Conversation model instance (new or existing)
        
        Raises:
            ValueError: If tenant_id or customer_phone is invalid
        """
        if not tenant_id:
            raise ValueError("tenant_id is required")
        
        if not customer_phone or not customer_phone.strip():
            raise ValueError("customer_phone is required and cannot be empty")
        
        # Check for existing active conversation
        existing = await self._get_active_conversation(tenant_id, customer_phone)
        if existing:
            return existing
        
        # Create new conversation
        conversation = Conversation(
            tenant_id=tenant_id,
            customer_phone_number=customer_phone.strip(),
            customer_name=customer_name.strip() if customer_name else None,
            status="active",
            last_message_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        
        try:
            self.db.add(conversation)
            await self.db.commit()
            await self.db.refresh(conversation)
            return conversation
        except IntegrityError:
            # Handle race condition where another request created the conversation
            await self.db.rollback()
            existing = await self._get_active_conversation(tenant_id, customer_phone)
            if existing:
                return existing
            # If still not found, re-raise the error
            raise

    async def _get_active_conversation(
        self, tenant_id: uuid.UUID, customer_phone: str
    ) -> Optional[Conversation]:
        """
        Internal method to find active conversation for a customer.
        
        Args:
            tenant_id: UUID of the business (tenant)
            customer_phone: Customer's phone number
        
        Returns:
            Active Conversation or None
        """
        result = await self.db.execute(
            select(Conversation).where(
                and_(
                    Conversation.tenant_id == tenant_id,
                    Conversation.customer_phone_number == customer_phone.strip(),
                    Conversation.archived_at.is_(None),
                )
            )
        )
        return result.scalar_one_or_none()

    async def get_conversation(
        self, conversation_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Conversation]:
        """
        Retrieve a conversation by ID with tenant filtering.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Conversation model instance or None if not found
        """
        result = await self.db.execute(
            select(Conversation).where(
                and_(
                    Conversation.id == conversation_id,
                    Conversation.tenant_id == tenant_id,
                )
            )
        )
        return result.scalar_one_or_none()

    async def list_conversations(
        self,
        tenant_id: uuid.UUID,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        include_business: bool = False,
    ) -> list[Conversation]:
        """
        List conversations for a tenant with optional status filtering.
        
        Args:
            tenant_id: UUID of the business (tenant)
            status: Optional status filter (active, waiting_for_human, resolved, archived)
            limit: Maximum number of conversations to return (default: 50)
            offset: Number of conversations to skip for pagination (default: 0)
            include_business: Whether to eagerly load the related business (default: False)
        
        Returns:
            List of Conversation model instances ordered by last_message_at descending
        """
        from sqlalchemy.orm import selectinload

        query = select(Conversation).where(Conversation.tenant_id == tenant_id)

        # Eagerly load business relation if requested to avoid N+1 queries
        if include_business:
            query = query.options(selectinload(Conversation.business))

        # Apply status filter if provided
        if status:
            query = query.where(Conversation.status == status)
        
        # Order by most recent activity first
        query = query.order_by(Conversation.last_message_at.desc())
        
        # Apply pagination
        query = query.limit(limit).offset(offset)
        
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_conversation_status(
        self,
        conversation_id: uuid.UUID,
        tenant_id: uuid.UUID,
        new_status: str,
    ) -> Optional[Conversation]:
        """
        Update conversation status with tenant filtering.
        
        Valid statuses: active, waiting_for_human, resolved, archived
        When status is set to 'archived', sets archived_at timestamp.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
            new_status: New status value
        
        Returns:
            Updated Conversation model instance or None if not found
        
        Raises:
            ValueError: If new_status is invalid
        """
        valid_statuses = {"active", "waiting_for_human", "resolved", "archived"}
        if new_status not in valid_statuses:
            raise ValueError(
                f"Invalid status '{new_status}'. Must be one of: {', '.join(valid_statuses)}"
            )
        
        # Retrieve conversation with tenant filtering
        conversation = await self.get_conversation(conversation_id, tenant_id)
        
        if not conversation:
            return None
        
        # Update status
        conversation.status = new_status
        
        # Set archived_at if archiving
        if new_status == "archived" and not conversation.archived_at:
            conversation.archived_at = datetime.now(timezone.utc).replace(tzinfo=None)
        elif new_status != "archived" and conversation.archived_at:
            # Clear archived_at if unarchiving
            conversation.archived_at = None
        
        await self.db.commit()
        await self.db.refresh(conversation)
        
        return conversation

    async def update_last_message_time(
        self, conversation_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Conversation]:
        """
        Update the last_message_at timestamp for a conversation.
        
        Should be called when a new message is added to the conversation.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Updated Conversation model instance or None if not found
        """
        conversation = await self.get_conversation(conversation_id, tenant_id)
        
        if not conversation:
            return None
        
        conversation.last_message_at = datetime.now(timezone.utc).replace(tzinfo=None)
        
        await self.db.commit()
        await self.db.refresh(conversation)
        
        return conversation

    async def get_conversation_with_messages(
        self, conversation_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Conversation]:
        """
        Retrieve a conversation with its messages eagerly loaded.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Conversation model instance with messages relationship loaded, or None
        """
        from sqlalchemy.orm import selectinload
        
        result = await self.db.execute(
            select(Conversation)
            .options(selectinload(Conversation.messages))
            .where(
                and_(
                    Conversation.id == conversation_id,
                    Conversation.tenant_id == tenant_id,
                )
            )
        )
        return result.scalar_one_or_none()

    async def count_conversations_by_status(
        self, tenant_id: uuid.UUID, status: Optional[str] = None
    ) -> int:
        """
        Count conversations for a tenant, optionally filtered by status.
        
        Args:
            tenant_id: UUID of the business (tenant)
            status: Optional status filter
        
        Returns:
            Count of conversations matching criteria
        """
        from sqlalchemy import func
        
        query = select(func.count(Conversation.id)).where(
            Conversation.tenant_id == tenant_id
        )
        
        if status:
            query = query.where(Conversation.status == status)
        
        result = await self.db.execute(query)
        return result.scalar_one()

