"""Pydantic schemas for audit log API responses.

Requirements: 16.6
"""

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class AuditLogResponse(BaseModel):
    """
    Schema for a single audit log entry in API responses.

    Requirements: 16.6
    """

    id: uuid.UUID = Field(..., description="Audit log entry UUID")
    tenant_id: Optional[uuid.UUID] = Field(
        None, description="Business (tenant) UUID — null for system operations"
    )
    user_id: Optional[uuid.UUID] = Field(
        None, description="Acting user UUID — null for automated operations"
    )
    action: str = Field(
        ..., description="Operation verb: CREATE, READ, UPDATE, DELETE, LOGIN, etc."
    )
    resource_type: str = Field(
        ..., description="Type of the affected resource, e.g. 'lead', 'conversation'"
    )
    resource_id: Optional[str] = Field(
        None, description="Primary key of the affected resource"
    )
    details: Optional[dict[str, Any]] = Field(
        None, description="Additional context (changed fields, request path, etc.)"
    )
    ip_address: Optional[str] = Field(None, description="Client IP address")
    created_at: datetime = Field(..., description="UTC timestamp of the operation")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "tenant_id": "123e4567-e89b-12d3-a456-426614174001",
                "user_id": "123e4567-e89b-12d3-a456-426614174002",
                "action": "CREATE",
                "resource_type": "lead",
                "resource_id": "123e4567-e89b-12d3-a456-426614174003",
                "details": {"http_method": "POST", "path": "/api/v1/leads", "status_code": 201},
                "ip_address": "192.168.1.1",
                "created_at": "2024-01-01T10:00:00Z",
            }
        },
    }


class AuditLogListResponse(BaseModel):
    """
    Schema for a paginated list of audit log entries.

    Requirements: 16.6
    """

    logs: list[AuditLogResponse] = Field(..., description="List of audit log entries")
    total: int = Field(..., description="Total count of entries matching filters")
    limit: int = Field(..., description="Page size")
    offset: int = Field(..., description="Pagination offset")

    model_config = {
        "json_schema_extra": {
            "example": {
                "logs": [],
                "total": 128,
                "limit": 50,
                "offset": 0,
            }
        }
    }
