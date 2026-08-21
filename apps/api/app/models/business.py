"""Business model - represents a tenant organization"""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.appointment import Appointment
    from app.models.conversation import Conversation
    from app.models.handover_metric import HandoverMetric
    from app.models.knowledge_document import KnowledgeDocument
    from app.models.lead import Lead
    from app.models.user import User


class Business(BaseModel):
    """
    Business model - represents a tenant organization using the platform.
    
    Each business has complete data isolation via tenant_id (which is the business id itself).
    """

    __tablename__ = "businesses"

    # Business information
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # WhatsApp configuration
    whatsapp_phone_number: Mapped[str | None] = mapped_column(String(20), unique=True)
    whatsapp_business_account_id: Mapped[str | None] = mapped_column(String(255))
    whatsapp_access_token: Mapped[str | None] = mapped_column(Text)

    # Calendar configuration
    calendar_provider: Mapped[str | None] = mapped_column(String(50))
    calendar_access_token: Mapped[str | None] = mapped_column(Text)
    calendar_refresh_token: Mapped[str | None] = mapped_column(Text)
    calendar_token_expiry: Mapped[str | None] = mapped_column(String(50))

    # Business configuration
    business_hours: Mapped[dict | None] = mapped_column(JSON)
    ai_configuration: Mapped[dict | None] = mapped_column(JSON)
    greeting_message: Mapped[str | None] = mapped_column(Text)

    # Relationships
    users: Mapped[list["User"]] = relationship(
        "User", back_populates="business", cascade="all, delete-orphan"
    )
    conversations: Mapped[list["Conversation"]] = relationship(
        "Conversation", back_populates="business", cascade="all, delete-orphan"
    )
    leads: Mapped[list["Lead"]] = relationship(
        "Lead", back_populates="business", cascade="all, delete-orphan"
    )
    appointments: Mapped[list["Appointment"]] = relationship(
        "Appointment", back_populates="business", cascade="all, delete-orphan"
    )
    knowledge_documents: Mapped[list["KnowledgeDocument"]] = relationship(
        "KnowledgeDocument", back_populates="business", cascade="all, delete-orphan"
    )
    handover_metrics: Mapped[list["HandoverMetric"]] = relationship(
        "HandoverMetric", back_populates="business", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Business(id={self.id}, name={self.name})>"
