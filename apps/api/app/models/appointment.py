"""Appointment model - represents scheduled events"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.business import Business
    from app.models.conversation import Conversation
    from app.models.lead import Lead


class Appointment(BaseModel):
    """
    Appointment model - represents a scheduled event for a customer.
    
    Each appointment belongs to exactly one business (tenant).
    Linked to conversations and leads for context.
    """

    __tablename__ = "appointments"
    __table_args__ = (
        Index("idx_appointments_tenant", "tenant_id"),
        Index("idx_appointments_status", "status"),
        Index("idx_appointments_start_time", "start_time"),
        Index("idx_appointments_calendar_event", "calendar_event_id"),
        # Composite indexes for common filtered/date-range queries
        Index("idx_appointments_tenant_start_time", "tenant_id", "start_time"),
        Index("idx_appointments_tenant_status", "tenant_id", "status"),
    )

    # Tenant relationship
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    # Source conversation and lead
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL")
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="SET NULL")
    )

    # Customer information
    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_email: Mapped[str | None] = mapped_column(String(255))

    # Appointment details
    service_type: Mapped[str | None] = mapped_column(String(255))
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[str] = mapped_column(
        String(50), default="pending", nullable=False
    )  # pending, confirmed, completed, canceled, rescheduled

    # Calendar integration
    calendar_event_id: Mapped[str | None] = mapped_column(String(255))

    # Additional notes
    notes: Mapped[str | None] = mapped_column(Text)

    # Relationships
    business: Mapped["Business"] = relationship("Business", back_populates="appointments")
    conversation: Mapped["Conversation | None"] = relationship(
        "Conversation", back_populates="appointments"
    )
    lead: Mapped["Lead | None"] = relationship("Lead", back_populates="appointments")

    def __repr__(self) -> str:
        return f"<Appointment(id={self.id}, customer_phone={self.customer_phone}, start_time={self.start_time}, status={self.status})>"
