"""Message model - represents individual messages in conversations"""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class Message(BaseModel):
    """
    Message model - represents a single message in a conversation.

    Messages are linked to conversations which belong to tenants.
    """

    __tablename__ = "messages"
    __table_args__ = (
        Index("idx_messages_conversation", "conversation_id"),
        Index("idx_messages_created_at", "created_at"),
        # Composite index for chronological message fetch within a conversation
        Index("idx_messages_conversation_created_at", "conversation_id", "created_at"),
    )

    # Conversation relationship
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Message content
    sender_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # customer, ai, human
    content: Mapped[str] = mapped_column(Text, nullable=False)
    message_type: Mapped[str] = mapped_column(
        String(50), default="text", nullable=False
    )  # text, image, document, button

    # Additional data.
    # NOTE: "metadata" is reserved by SQLAlchemy declarative API, so the Python
    # attribute is named extra_metadata while the DB column remains "metadata".
    extra_metadata: Mapped[dict | None] = mapped_column(JSON, name="metadata")
    whatsapp_message_id: Mapped[str | None] = mapped_column(String(255))

    # Relationships
    conversation: Mapped["Conversation"] = relationship("Conversation", back_populates="messages")

    def __repr__(self) -> str:
        return f"<Message(id={self.id}, sender={self.sender_type}, conversation_id={self.conversation_id})>"