"""Conversation management API endpoints.

Provides endpoints for business owners to:
- List and view conversations
- Read conversation message history
- Update conversation status (resolve, return to AI, archive)
- Post human responses into a conversation

All endpoints require a valid JWT Bearer token. The `tenant_id` is extracted from
the token and enforces that only conversations belonging to the authenticated business
are accessible.

Requirements: 12.3, 12.5, 12.7, 14.3, 14.5, 14.6, 14.7
"""

import logging
import uuid
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_tenant_id, get_db
from app.schemas.conversation import (
    ConversationListResponse,
    ConversationResponse,
    ConversationStatusUpdate,
    HumanMessageCreate,
    MessageListResponse,
    MessageResponse,
)
from app.schemas.errors import ErrorResponse
from app.services.conversation_service import ConversationService
from app.services.handover_metrics_service import HandoverMetricsService
from app.services.message_service import MessageService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/conversations", tags=["conversations"])

# ---------------------------------------------------------------------------
# Shared response documentation
# ---------------------------------------------------------------------------

_AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "Conversation not found"}}
_VALIDATION = {422: {"model": ErrorResponse, "description": "Validation error"}}


# ---------------------------------------------------------------------------
# List conversations
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=ConversationListResponse,
    summary="List conversations",
    description=(
        "Return a paginated list of conversations for the authenticated business, "
        "ordered by last message time (most recent first).\n\n"
        "**Status values:**\n"
        "- `active` — AI is handling the conversation\n"
        "- `waiting_for_human` — escalated to a human agent\n"
        "- `resolved` — conversation marked as resolved\n"
        "- `archived` — archived and hidden from the default view\n\n"
        "Omit `status` to return conversations in all statuses."
    ),
    responses={
        200: {
            "description": "Paginated list of conversations",
            "content": {
                "application/json": {
                    "example": {
                        "conversations": [
                            {
                                "id": "aaa00000-e89b-12d3-a456-426614174000",
                                "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
                                "customer_phone_number": "+1987654321",
                                "customer_name": "Alice Johnson",
                                "status": "waiting_for_human",
                                "last_message_at": "2024-06-15T10:30:00Z",
                                "created_at": "2024-06-15T10:00:00Z",
                                "updated_at": "2024-06-15T10:30:00Z",
                            }
                        ],
                        "total": 42,
                        "limit": 50,
                        "offset": 0,
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Invalid status value"},
        **_AUTH_RESPONSES,
        **_VALIDATION,
    },
)
async def list_conversations(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
    conversation_status: Optional[str] = Query(
        None,
        alias="status",
        description="Filter by status: active, waiting_for_human, resolved, archived",
    ),
    limit: int = Query(50, ge=1, le=100, description="Page size (max 100)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
) -> ConversationListResponse:
    """
    List conversations for the authenticated business.

    Results are ordered by last message time (most recent first).
    Supports optional filtering by conversation status.

    **Requirements: 12.7**
    """
    if conversation_status:
        valid_statuses = {"active", "waiting_for_human", "resolved", "archived"}
        if conversation_status not in valid_statuses:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Invalid status '{conversation_status}'. "
                    f"Must be one of: {', '.join(sorted(valid_statuses))}"
                ),
            )

    service = ConversationService(db)
    conversations = await service.list_conversations(
        tenant_id=tenant_id,
        status=conversation_status,
        limit=limit,
        offset=offset,
    )
    total = await service.count_conversations_by_status(
        tenant_id=tenant_id,
        status=conversation_status,
    )

    return ConversationListResponse(
        conversations=[ConversationResponse.model_validate(c) for c in conversations],
        total=total,
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# Get conversation detail
# ---------------------------------------------------------------------------


@router.get(
    "/{conversation_id}",
    response_model=ConversationResponse,
    summary="Get conversation by ID",
    description=(
        "Return full details for a single conversation. "
        "Returns `404` if the conversation does not belong to the authenticated business."
    ),
    responses={
        200: {"description": "Conversation details"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
    },
)
async def get_conversation(
    conversation_id: UUID,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
) -> ConversationResponse:
    """
    Get a single conversation by ID.

    Enforces tenant isolation — only returns the conversation if it belongs
    to the authenticated business.

    **Requirements: 12.7**
    """
    service = ConversationService(db)
    conversation = await service.get_conversation(
        conversation_id=conversation_id,
        tenant_id=tenant_id,
    )

    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    return ConversationResponse.model_validate(conversation)


# ---------------------------------------------------------------------------
# Get conversation messages
# ---------------------------------------------------------------------------


@router.get(
    "/{conversation_id}/messages",
    response_model=MessageListResponse,
    summary="Get conversation messages",
    description=(
        "Return the full message history for a conversation in **chronological order** "
        "(oldest first).\n\n"
        "**Sender types:**\n"
        "- `customer` — message sent by the customer via WhatsApp\n"
        "- `ai` — response generated by the AI receptionist\n"
        "- `human` — response sent by the business owner from the dashboard"
    ),
    responses={
        200: {
            "description": "Paginated message list",
            "content": {
                "application/json": {
                    "example": {
                        "messages": [
                            {
                                "id": "bbb00000-e89b-12d3-a456-426614174000",
                                "conversation_id": "aaa00000-e89b-12d3-a456-426614174000",
                                "sender_type": "customer",
                                "content": "Hi, I'd like to book an appointment",
                                "message_type": "text",
                                "whatsapp_message_id": "wamid.xxx",
                                "created_at": "2024-06-15T10:00:00Z",
                            },
                            {
                                "id": "ccc00000-e89b-12d3-a456-426614174000",
                                "conversation_id": "aaa00000-e89b-12d3-a456-426614174000",
                                "sender_type": "ai",
                                "content": "I'd be happy to help you schedule an appointment! What service are you interested in?",
                                "message_type": "text",
                                "whatsapp_message_id": None,
                                "created_at": "2024-06-15T10:00:05Z",
                            },
                        ],
                        "total": 14,
                        "limit": 100,
                        "offset": 0,
                    }
                }
            },
        },
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
    },
)
async def get_conversation_messages(
    conversation_id: UUID,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(100, ge=1, le=500, description="Page size (max 500)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
) -> MessageListResponse:
    """
    Retrieve messages for a conversation in chronological order.

    Enforces tenant isolation — verifies the conversation belongs to the
    authenticated business before returning messages.

    **Requirements: 12.3, 12.7**
    """
    conversation_service = ConversationService(db)
    conversation = await conversation_service.get_conversation(
        conversation_id=conversation_id,
        tenant_id=tenant_id,
    )
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    message_service = MessageService(db)
    messages = await message_service.list_messages(
        conversation_id=conversation_id,
        tenant_id=tenant_id,
        limit=limit,
        offset=offset,
    )
    total = await message_service.count_messages(
        conversation_id=conversation_id,
        tenant_id=tenant_id,
    )

    return MessageListResponse(
        messages=[MessageResponse.model_validate(m) for m in messages],
        total=total,
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# Update conversation status
# ---------------------------------------------------------------------------


@router.put(
    "/{conversation_id}/status",
    response_model=ConversationResponse,
    summary="Update conversation status",
    description=(
        "Change the status of a conversation. Business owners use this to:\n\n"
        "- Set `resolved` after handling a human-handover case\n"
        "- Set `active` to return control to the AI after resolution or handover\n"
        "- Set `archived` to hide a completed conversation from the default view\n"
        "- Set `waiting_for_human` to manually escalate (normally done automatically by the AI)\n\n"
        "**Valid transitions:**\n"
        "- `active` → `waiting_for_human`, `resolved`, `archived`\n"
        "- `waiting_for_human` → `active`, `resolved`, `archived`\n"
        "- `resolved` → `active`, `archived`\n"
        "- `archived` → `active`"
    ),
    responses={
        200: {"description": "Conversation status updated"},
        400: {"model": ErrorResponse, "description": "Invalid status value or transition"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
        **_VALIDATION,
    },
)
async def update_conversation_status(
    conversation_id: UUID,
    status_update: ConversationStatusUpdate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
) -> ConversationResponse:
    """
    Update the status of a conversation.

    **Requirements: 14.6, 12.5**
    """
    service = ConversationService(db)

    try:
        conversation = await service.update_conversation_status(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            new_status=status_update.status,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    logger.info(
        "Conversation %s status updated to '%s' by tenant %s",
        conversation_id,
        status_update.status,
        tenant_id,
    )

    # Record handover resolution when conversation moves to resolved or active
    # after being in waiting_for_human.
    if status_update.status in ("resolved", "active"):
        try:
            metrics_service = HandoverMetricsService(db)
            await metrics_service.record_resolution(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
            )
        except Exception as exc:
            # Non-fatal — log and continue so the status update still succeeds.
            logger.warning(
                "Failed to record handover resolution metric for conversation %s: %s",
                conversation_id,
                exc,
            )

    return ConversationResponse.model_validate(conversation)


# ---------------------------------------------------------------------------
# Post human reply
# ---------------------------------------------------------------------------


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Send a human response",
    description=(
        "Post a message from the business owner (human) into a conversation.\n\n"
        "This is used during **human handover** — when `waiting_for_human` is active, "
        "the business owner can reply directly from the dashboard.\n\n"
        "The message is stored with `sender_type='human'` and appears in the conversation "
        "history. Note: this endpoint persists the message but does **not** automatically "
        "deliver it over WhatsApp — WhatsApp delivery is handled separately by the message "
        "sending service."
    ),
    responses={
        201: {
            "description": "Human message created",
            "content": {
                "application/json": {
                    "example": {
                        "id": "ddd00000-e89b-12d3-a456-426614174000",
                        "conversation_id": "aaa00000-e89b-12d3-a456-426614174000",
                        "sender_type": "human",
                        "content": "Hi Alice, I've checked our schedule and we have availability on Thursday at 2 PM.",
                        "message_type": "text",
                        "whatsapp_message_id": None,
                        "created_at": "2024-06-15T11:00:00Z",
                    }
                }
            },
        },
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
        **_VALIDATION,
        500: {"model": ErrorResponse, "description": "Failed to save message"},
    },
)
async def post_human_message(
    conversation_id: UUID,
    message_data: HumanMessageCreate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """
    Send a human (business owner) message into a conversation.

    **Requirements: 14.5**
    """
    conversation_service = ConversationService(db)
    conversation = await conversation_service.get_conversation(
        conversation_id=conversation_id,
        tenant_id=tenant_id,
    )
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    message_service = MessageService(db)
    try:
        message = await message_service.create_message(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            sender_type="human",
            content=message_data.content,
            message_type=message_data.message_type,
        )
    except Exception as e:
        logger.error(
            "Failed to create human message for conversation %s: %s",
            conversation_id,
            e,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save message",
        )

    # Update conversation last_message_at
    await conversation_service.update_last_message_time(
        conversation_id=conversation_id,
        tenant_id=tenant_id,
    )

    logger.info(
        "Human message posted to conversation %s by tenant %s",
        conversation_id,
        tenant_id,
    )

    # Record first human response time for handover metrics (idempotent).
    try:
        metrics_service = HandoverMetricsService(db)
        await metrics_service.record_human_first_response(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
        )
    except Exception as exc:
        logger.warning(
            "Failed to record human first response metric for conversation %s: %s",
            conversation_id,
            exc,
        )

    return MessageResponse.model_validate(message)
