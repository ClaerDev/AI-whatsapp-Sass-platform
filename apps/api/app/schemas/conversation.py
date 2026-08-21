"""Conversation and Message Pydantic schemas.

Covers:
- Conversation list/detail responses
- Conversation status update request
- Message list responses
- Human message creation (business owner replies)

Requirements: 12.3, 12.5, 12.7, 14.5, 14.6
"""

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.validators import validate_safe_string
from app.utils.sanitization import check_injection_patterns


# ---------------------------------------------------------------------------
# Message schemas
# ---------------------------------------------------------------------------


class MessageResponse(BaseModel):
    """Schema for a single message in a conversation."""

    id: uuid.UUID = Field(..., description="Message UUID")
    conversation_id: uuid.UUID = Field(..., description="Parent conversation UUID")
    sender_type: str = Field(
        ...,
        description="Who sent this message: 'customer', 'ai', or 'human'",
    )
    content: str = Field(..., description="Message text content")
    message_type: str = Field(default="text", description="Message type (text, image, etc.)")
    whatsapp_message_id: Optional[str] = Field(
        None, description="WhatsApp message ID for tracking"
    )
    created_at: datetime = Field(..., description="When the message was sent")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "conversation_id": "123e4567-e89b-12d3-a456-426614174001",
                "sender_type": "customer",
                "content": "What are your business hours?",
                "message_type": "text",
                "whatsapp_message_id": "wamid.123",
                "created_at": "2024-01-01T10:00:00Z",
            }
        },
    }


class MessageListResponse(BaseModel):
    """Paginated list of messages for a conversation."""

    messages: list[MessageResponse] = Field(..., description="List of messages")
    total: int = Field(..., description="Total message count")
    limit: int = Field(..., description="Page size limit")
    offset: int = Field(..., description="Pagination offset")

    model_config = {
        "json_schema_extra": {
            "example": {
                "messages": [],
                "total": 12,
                "limit": 50,
                "offset": 0,
            }
        }
    }


class HumanMessageCreate(BaseModel):
    """
    Schema for a business owner sending a message into a conversation.

    Requirements: 14.5
    """

    content: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        description="Message text content",
    )
    message_type: str = Field(default="text", description="Message type")

    @field_validator("content")
    @classmethod
    def content_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Message content cannot be empty")
        cleaned = validate_safe_string(v, field_name="content", max_length=4096)
        cleaned = check_injection_patterns(cleaned or v, field_name="content", check_sql=False)
        return cleaned or v

    model_config = {
        "json_schema_extra": {
            "example": {
                "content": "Hi, I'm here to help you. Could you tell me more about your issue?",
                "message_type": "text",
            }
        }
    }


# ---------------------------------------------------------------------------
# Conversation schemas
# ---------------------------------------------------------------------------


class ConversationResponse(BaseModel):
    """Schema for a single conversation in list or detail views."""

    id: uuid.UUID = Field(..., description="Conversation UUID")
    tenant_id: uuid.UUID = Field(..., description="Business (tenant) UUID")
    customer_phone_number: str = Field(..., description="Customer phone number")
    customer_name: Optional[str] = Field(None, description="Customer display name")
    status: str = Field(
        ...,
        description="Conversation status: active, waiting_for_human, resolved, archived",
    )
    last_message_at: Optional[datetime] = Field(
        None, description="Timestamp of the last message"
    )
    created_at: datetime = Field(..., description="When the conversation was created")
    updated_at: datetime = Field(..., description="Last update timestamp")
    archived_at: Optional[datetime] = Field(
        None, description="When the conversation was archived, if applicable"
    )

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "tenant_id": "123e4567-e89b-12d3-a456-426614174001",
                "customer_phone_number": "+1234567890",
                "customer_name": "Jane Doe",
                "status": "active",
                "last_message_at": "2024-01-01T10:05:00Z",
                "created_at": "2024-01-01T10:00:00Z",
                "updated_at": "2024-01-01T10:05:00Z",
                "archived_at": None,
            }
        },
    }


class ConversationListResponse(BaseModel):
    """Paginated list of conversations."""

    conversations: list[ConversationResponse] = Field(
        ..., description="List of conversations"
    )
    total: int = Field(..., description="Total count matching filters")
    limit: int = Field(..., description="Page size limit")
    offset: int = Field(..., description="Pagination offset")

    model_config = {
        "json_schema_extra": {
            "example": {
                "conversations": [],
                "total": 42,
                "limit": 50,
                "offset": 0,
            }
        }
    }


class ConversationStatusUpdate(BaseModel):
    """
    Schema for updating a conversation's status.

    Business owners use this to:
    - Resolve a conversation (``resolved``) — closes the human interaction
    - Return a conversation to AI handling (``active``) — after resolution
    - Archive a completed conversation (``archived``)

    Requirements: 14.6, 12.5
    """

    status: str = Field(
        ...,
        description=(
            "New status. Allowed values: "
            "'active' (return to AI handling), "
            "'waiting_for_human', "
            "'resolved' (human closed the conversation), "
            "'archived'"
        ),
    )

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        valid = {"active", "waiting_for_human", "resolved", "archived"}
        if v not in valid:
            raise ValueError(
                f"Invalid status '{v}'. Must be one of: {', '.join(sorted(valid))}"
            )
        return v

    model_config = {
        "json_schema_extra": {
            "example": {"status": "resolved"}
        }
    }
