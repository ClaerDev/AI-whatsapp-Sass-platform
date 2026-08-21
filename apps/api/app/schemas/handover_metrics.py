"""Pydantic schemas for handover metrics API endpoints.

Requirements: 14.7
"""

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class HandoverMetricResponse(BaseModel):
    """Schema for a single HandoverMetric row."""

    id: uuid.UUID = Field(..., description="Metric UUID")
    tenant_id: uuid.UUID = Field(..., description="Business (tenant) UUID")
    conversation_id: uuid.UUID = Field(..., description="Conversation UUID")
    handover_at: datetime = Field(..., description="When the handover was triggered")
    first_human_response_at: Optional[datetime] = Field(
        None, description="When the first human message was sent after handover"
    )
    resolved_at: Optional[datetime] = Field(
        None, description="When the conversation was resolved after handover"
    )
    response_seconds: Optional[float] = Field(
        None, description="Seconds from handover to first human response"
    )
    resolution_seconds: Optional[float] = Field(
        None, description="Seconds from handover to resolution"
    )
    trigger_reason: Optional[str] = Field(
        None,
        description=(
            "Why the handover was triggered: "
            "explicit_request, low_confidence, out_of_scope, complex_intent, other"
        ),
    )
    created_at: datetime = Field(..., description="Row creation timestamp")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "tenant_id": "123e4567-e89b-12d3-a456-426614174001",
                "conversation_id": "123e4567-e89b-12d3-a456-426614174002",
                "handover_at": "2024-01-01T10:00:00Z",
                "first_human_response_at": "2024-01-01T10:05:00Z",
                "resolved_at": "2024-01-01T10:20:00Z",
                "response_seconds": 300.0,
                "resolution_seconds": 1200.0,
                "trigger_reason": "explicit_request",
                "created_at": "2024-01-01T10:00:00Z",
            }
        },
    }


class TenantHandoverMetricsResponse(BaseModel):
    """Schema for aggregate handover metrics for a tenant."""

    tenant_id: uuid.UUID = Field(..., description="Business (tenant) UUID")
    total_conversations: int = Field(..., description="Total conversations in the period")
    total_handovers: int = Field(
        ..., description="Number of conversations escalated to a human"
    )
    handover_rate: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Proportion of conversations escalated (0.0–1.0)",
    )
    avg_response_seconds: Optional[float] = Field(
        None,
        description=(
            "Average seconds from handover trigger to first human reply. "
            "null when no completed response times are available."
        ),
    )
    avg_resolution_seconds: Optional[float] = Field(
        None,
        description=(
            "Average seconds from handover trigger to conversation resolution. "
            "null when no resolved handovers are available."
        ),
    )
    trigger_breakdown: dict[str, int] = Field(
        default_factory=dict,
        description="Count of handovers by trigger_reason label",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "tenant_id": "123e4567-e89b-12d3-a456-426614174001",
                "total_conversations": 100,
                "total_handovers": 15,
                "handover_rate": 0.15,
                "avg_response_seconds": 240.5,
                "avg_resolution_seconds": 900.0,
                "trigger_breakdown": {
                    "explicit_request": 8,
                    "low_confidence": 4,
                    "out_of_scope": 2,
                    "complex_intent": 1,
                },
            }
        }
    }


class HandoverMetricsListResponse(BaseModel):
    """Paginated list of individual HandoverMetric rows."""

    metrics: list[HandoverMetricResponse] = Field(
        ..., description="List of handover metric rows"
    )
    total_handovers: int = Field(..., description="Total handover events (unfiltered count)")
    limit: int = Field(..., description="Page size limit")
    offset: int = Field(..., description="Pagination offset")

    model_config = {
        "json_schema_extra": {
            "example": {
                "metrics": [],
                "total_handovers": 15,
                "limit": 50,
                "offset": 0,
            }
        }
    }
