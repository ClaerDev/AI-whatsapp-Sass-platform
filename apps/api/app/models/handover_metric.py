"""HandoverMetric model - stores per-conversation handover event data.

Each row records a single handover lifecycle for a conversation:
  - handover_at: when the conversation was escalated to waiting_for_human
  - first_human_response_at: when a human agent first replied
  - resolved_at: when the conversation was marked resolved after the handover
  - response_seconds: computed (first_human_response_at - handover_at) in seconds
  - resolution_seconds: computed (resolved_at - handover_at) in seconds
  - trigger_reason: why the handover was triggered

The aggregate handover_rate per tenant is derived by comparing the count of
HandoverMetric rows against the total conversation count via the service layer.

Requirements: 14.7
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BaseModel

if TYPE_CHECKING:
    from app.models.business import Business
    from app.models.conversation import Conversation


class HandoverMetric(BaseModel):
    """
    Tracks handover lifecycle metrics for a single conversation escalation.

    Columns:
    - tenant_id: FK to businesses (for multi-tenancy filtering)
    - conversation_id: FK to conversations
    - handover_at: timestamp when status changed to waiting_for_human
    - first_human_response_at: timestamp of the first human message after handover
    - resolved_at: timestamp when conversation was marked resolved/active after handover
    - response_seconds: seconds between handover_at and first_human_response_at
    - resolution_seconds: seconds between handover_at and resolved_at
    - trigger_reason: short label for what triggered the handover
      (explicit_request, low_confidence, out_of_scope, complex_intent, other)
    """

    __tablename__ = "handover_metrics"
    __table_args__ = (
        Index("idx_handover_metrics_tenant", "tenant_id"),
        Index("idx_handover_metrics_conversation", "conversation_id"),
        Index("idx_handover_metrics_handover_at", "handover_at"),
    )

    # Tenant relationship
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Conversation relationship
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Handover lifecycle timestamps
    handover_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    first_human_response_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Computed durations (stored for query efficiency)
    response_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    resolution_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Why handover was triggered
    trigger_reason: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True
    )  # explicit_request, low_confidence, out_of_scope, complex_intent, other

    # Relationships
    business: Mapped["Business"] = relationship("Business", back_populates="handover_metrics")
    conversation: Mapped["Conversation"] = relationship(
        "Conversation", back_populates="handover_metric"
    )

    def __repr__(self) -> str:
        return (
            f"<HandoverMetric(id={self.id}, "
            f"conversation_id={self.conversation_id}, "
            f"handover_at={self.handover_at}, "
            f"trigger_reason={self.trigger_reason})>"
        )
