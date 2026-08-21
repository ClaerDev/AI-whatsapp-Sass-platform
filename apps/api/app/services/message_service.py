"""Message service layer for managing conversation messages"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.message import Message
from app.models.conversation import Conversation


class MessageService:
    """
    Service layer for message management.
    
    Handles message creation, retrieval, and ensures multi-tenancy isolation
    by filtering all queries through conversations with tenant_id.
    
    Implements business logic for:
    - Creating messages linked to conversations
    - Retrieving messages ordered chronologically
    - Storing message metadata (sender_type, message_type, whatsapp_message_id)
    - Updating conversation last_message_at timestamp
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_message(
        self,
        conversation_id: uuid.UUID,
        tenant_id: uuid.UUID,
        sender_type: str,
        content: str,
        message_type: str = "text",
        metadata: Optional[dict] = None,
        whatsapp_message_id: Optional[str] = None,
    ) -> Optional[Message]:
        """
        Create a new message in a conversation.
        
        Validates that the conversation exists and belongs to the tenant.
        Automatically updates the conversation's last_message_at timestamp.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
            sender_type: Type of sender (customer, ai, human)
            content: Message content text
            message_type: Type of message (text, image, document, button) - default: text
            metadata: Optional additional metadata as JSON
            whatsapp_message_id: Optional WhatsApp message ID for tracking
        
        Returns:
            Message model instance or None if conversation not found
        
        Raises:
            ValueError: If required fields are invalid or sender_type is invalid
        """
        # Validate required fields
        if not conversation_id:
            raise ValueError("conversation_id is required")
        
        if not tenant_id:
            raise ValueError("tenant_id is required")
        
        if not content or not content.strip():
            raise ValueError("content is required and cannot be empty")
        
        # Validate sender_type
        valid_sender_types = {"customer", "ai", "human"}
        if sender_type not in valid_sender_types:
            raise ValueError(
                f"Invalid sender_type '{sender_type}'. Must be one of: {', '.join(valid_sender_types)}"
            )
        
        # Verify conversation exists and belongs to tenant
        conversation = await self._get_conversation(conversation_id, tenant_id)
        if not conversation:
            return None
        
        # Create message
        message = Message(
            conversation_id=conversation_id,
            sender_type=sender_type,
            content=content.strip(),
            message_type=message_type,
            extra_metadata=metadata,
            whatsapp_message_id=whatsapp_message_id,
        )
        
        self.db.add(message)
        
        # Update conversation's last_message_at
        conversation.last_message_at = datetime.now(timezone.utc).replace(tzinfo=None)
        
        await self.db.commit()
        await self.db.refresh(message)
        
        return message

    async def get_message(
        self, message_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Message]:
        """
        Retrieve a message by ID with tenant filtering.
        
        Ensures the message's conversation belongs to the specified tenant.
        
        Args:
            message_id: UUID of the message
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Message model instance or None if not found or access denied
        """
        result = await self.db.execute(
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                and_(
                    Message.id == message_id,
                    Conversation.tenant_id == tenant_id,
                )
            )
        )
        return result.scalar_one_or_none()

    async def list_messages(
        self,
        conversation_id: uuid.UUID,
        tenant_id: uuid.UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Message]:
        """
        List messages for a conversation ordered chronologically.
        
        Returns messages in ascending order by created_at (oldest first)
        so they can be displayed in conversation order.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
            limit: Maximum number of messages to return (default: 100)
            offset: Number of messages to skip for pagination (default: 0)
        
        Returns:
            List of Message model instances ordered by created_at ascending
        """
        # Verify conversation exists and belongs to tenant
        conversation = await self._get_conversation(conversation_id, tenant_id)
        if not conversation:
            return []
        
        # Query messages ordered chronologically
        query = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
        
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def count_messages(
        self, conversation_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> int:
        """
        Count total messages in a conversation.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Count of messages in the conversation
        """
        from sqlalchemy import func
        
        # Verify conversation exists and belongs to tenant
        conversation = await self._get_conversation(conversation_id, tenant_id)
        if not conversation:
            return 0
        
        result = await self.db.execute(
            select(func.count(Message.id)).where(
                Message.conversation_id == conversation_id
            )
        )
        return result.scalar_one()

    async def get_latest_message(
        self, conversation_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Message]:
        """
        Get the most recent message in a conversation.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Latest Message model instance or None if no messages exist
        """
        # Verify conversation exists and belongs to tenant
        conversation = await self._get_conversation(conversation_id, tenant_id)
        if not conversation:
            return None
        
        result = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_messages_by_sender_type(
        self,
        conversation_id: uuid.UUID,
        tenant_id: uuid.UUID,
        sender_type: str,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Message]:
        """
        List messages filtered by sender type.
        
        Useful for retrieving only customer messages, AI messages, or human messages.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
            sender_type: Filter by sender type (customer, ai, human)
            limit: Maximum number of messages to return (default: 100)
            offset: Number of messages to skip for pagination (default: 0)
        
        Returns:
            List of Message model instances filtered by sender_type, ordered chronologically
        """
        # Verify conversation exists and belongs to tenant
        conversation = await self._get_conversation(conversation_id, tenant_id)
        if not conversation:
            return []
        
        # Validate sender_type
        valid_sender_types = {"customer", "ai", "human"}
        if sender_type not in valid_sender_types:
            raise ValueError(
                f"Invalid sender_type '{sender_type}'. Must be one of: {', '.join(valid_sender_types)}"
            )
        
        query = (
            select(Message)
            .where(
                and_(
                    Message.conversation_id == conversation_id,
                    Message.sender_type == sender_type,
                )
            )
            .order_by(Message.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
        
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def _get_conversation(
        self, conversation_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Conversation]:
        """
        Internal method to verify conversation exists and belongs to tenant.
        
        Args:
            conversation_id: UUID of the conversation
            tenant_id: UUID of the business (tenant)
        
        Returns:
            Conversation model instance or None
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


