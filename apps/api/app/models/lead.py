"""Lead model - represents qualified customer contacts"""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.appointment import Appointment
    from app.models.business import Business
    from app.models.conversation import Conversation


class Lead(BaseModel):
    """
    Lead model - represents a qualified customer contact.
    
    Each lead belongs to exactly one business (tenant).
    Unique per customer phone number and tenant.
    """

    __tablename__ = "leads"
    __table_args__ = (
        Index("idx_leads_tenant", "tenant_id"),
        Index("idx_leads_status", "qualification_status"),
        Index("idx_leads_tenant_phone", "tenant_id", "customer_phone", unique=True),
        # Composite index for ordered list queries
        Index("idx_leads_tenant_created_at", "tenant_id", "created_at"),
    )

    # Tenant relationship
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    # Source conversation
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL")
    )

    # Customer information
    customer_name: Mapped[str | None] = mapped_column(String(255))
    customer_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_email: Mapped[str | None] = mapped_column(String(255))

    # Lead details
    service_interest: Mapped[str | None] = mapped_column(Text)
    qualification_status: Mapped[str] = mapped_column(
        String(50), default="new", nullable=False
    )  # new, qualified, contacted, converted, lost
    notes: Mapped[str | None] = mapped_column(Text)

    # Relationships
    business: Mapped["Business"] = relationship("Business", back_populates="leads")
    conversation: Mapped["Conversation | None"] = relationship("Conversation", back_populates="leads")
    appointments: Mapped[list["Appointment"]] = relationship("Appointment", back_populates="lead")

    def __repr__(self) -> str:
        return f"<Lead(id={self.id}, customer_phone={self.customer_phone}, status={self.qualification_status})>"
