"""Conversation model - represents customer interactions"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.appointment import Appointment
    from app.models.business import Business
    from app.models.handover_metric import HandoverMetric
    from app.models.lead import Lead
    from app.models.message import Message


class Conversation(BaseModel):
    """
    Conversation model - represents a message exchange between a customer and AI agent.
    
    Each conversation belongs to exactly one business (tenant).
    Only one active conversation per customer-tenant pair is allowed.
    """

    __tablename__ = "conversations"
    __table_args__ = (
        Index("idx_conversations_tenant", "tenant_id"),
        Index("idx_conversations_status", "status"),
        Index("idx_conversations_customer_phone", "customer_phone_number"),
        Index(
            "idx_conversations_tenant_customer_active",
            "tenant_id",
            "customer_phone_number",
            unique=True,
            postgresql_where="archived_at IS NULL",
        ),
        # Composite indexes for common filtered/ordered list queries
        Index("idx_conversations_tenant_status", "tenant_id", "status"),
        Index("idx_conversations_tenant_last_message", "tenant_id", "last_message_at"),
    )

    # Tenant relationship
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    # Customer information
    customer_phone_number: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_name: Mapped[str | None] = mapped_column(String(255))

    # Conversation status
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="active"
    )  # active, waiting_for_human, resolved, archived

    # Timestamps
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)

    # Relationships
    business: Mapped["Business"] = relationship("Business", back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        "Message", back_populates="conversation", cascade="all, delete-orphan", order_by="Message.created_at"
    )
    leads: Mapped[list["Lead"]] = relationship("Lead", back_populates="conversation")
    appointments: Mapped[list["Appointment"]] = relationship(
        "Appointment", back_populates="conversation"
    )
    handover_metric: Mapped[list["HandoverMetric"]] = relationship(
        "HandoverMetric", back_populates="conversation", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Conversation(id={self.id}, customer_phone={self.customer_phone_number}, status={self.status})>"
