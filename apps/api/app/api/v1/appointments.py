"""Appointment management API endpoints.

All endpoints require a valid JWT Bearer token.
The `tenant_id` from the token scopes all operations to the authenticated business.

Requirements: 7.2, 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_current_tenant_id
from app.services.appointment_service import AppointmentService
from app.services.calendar import GoogleCalendarAPIError
from app.schemas.appointment import (
    AppointmentCreate,
    AppointmentUpdate,
    AppointmentResponse,
    AppointmentListResponse,
)
from app.schemas.errors import ErrorResponse

router = APIRouter(prefix="/appointments", tags=["appointments"])

# ---------------------------------------------------------------------------
# Shared response documentation
# ---------------------------------------------------------------------------

_AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "Appointment not found"}}
_VALIDATION = {422: {"model": ErrorResponse, "description": "Validation error"}}

_APPT_EXAMPLE = {
    "id": "fab00000-e89b-12d3-a456-426614174000",
    "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
    "conversation_id": "aaa00000-e89b-12d3-a456-426614174000",
    "lead_id": "ead00000-e89b-12d3-a456-426614174000",
    "customer_name": "Alice Johnson",
    "customer_phone": "+1987654321",
    "customer_email": "alice@example.com",
    "service_type": "Teeth whitening consultation",
    "start_time": "2024-07-01T14:00:00Z",
    "end_time": "2024-07-01T15:00:00Z",
    "status": "confirmed",
    "calendar_event_id": "abc123xyz",
    "notes": "First visit",
    "created_at": "2024-06-15T11:00:00Z",
    "updated_at": "2024-06-15T11:05:00Z",
}


@router.get(
    "",
    response_model=AppointmentListResponse,
    summary="List appointments",
    description=(
        "Return a paginated list of appointments for the authenticated business, "
        "ordered by start time (upcoming first).\n\n"
        "**Status values:**\n"
        "- `pending` — requested but not yet confirmed\n"
        "- `confirmed` — confirmed by the business\n"
        "- `completed` — appointment has taken place\n"
        "- `canceled` — canceled by either party\n"
        "- `rescheduled` — moved to a new time slot\n\n"
        "Use `start_date` and `end_date` to filter by date range (ISO 8601 format)."
    ),
    responses={
        200: {
            "description": "Paginated appointment list",
            "content": {
                "application/json": {
                    "example": {
                        "appointments": [_APPT_EXAMPLE],
                        "total": 8,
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
async def list_appointments(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        description="Filter by status: pending, confirmed, completed, canceled, rescheduled",
    ),
    start_date: Optional[datetime] = Query(
        None,
        description="Include appointments starting after this datetime (ISO 8601)",
    ),
    end_date: Optional[datetime] = Query(
        None,
        description="Include appointments starting before this datetime (ISO 8601)",
    ),
    limit: int = Query(50, ge=1, le=100, description="Page size (max 100)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
):
    """
    List appointments for the current business.

    **Requirements: 18.6, 18.3**
    """
    service = AppointmentService(db)

    if status_filter:
        valid_statuses = {"pending", "confirmed", "completed", "canceled", "rescheduled"}
        if status_filter not in valid_statuses:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status. Must be one of: {', '.join(valid_statuses)}",
            )

    appointments = await service.list_appointments(
        tenant_id=tenant_id,
        status=status_filter,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        offset=offset,
    )

    total = await service.count_appointments_by_status(
        tenant_id=tenant_id,
        status=status_filter,
        start_date=start_date,
        end_date=end_date,
    )

    return AppointmentListResponse(
        appointments=[AppointmentResponse.model_validate(appt) for appt in appointments],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{appointment_id}",
    response_model=AppointmentResponse,
    summary="Get appointment by ID",
    description=(
        "Return the full details for a single appointment. "
        "Returns `404` if the appointment does not belong to the authenticated business."
    ),
    responses={
        200: {
            "description": "Appointment details",
            "content": {"application/json": {"example": _APPT_EXAMPLE}},
        },
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
    },
)
async def get_appointment(
    appointment_id: UUID,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Get a specific appointment by ID.

    **Requirements: 18.6, 18.2**
    """
    service = AppointmentService(db)
    appointment = await service.get_appointment(
        appointment_id=appointment_id,
        tenant_id=tenant_id
    )

    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )

    return AppointmentResponse.model_validate(appointment)


@router.post(
    "",
    response_model=AppointmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an appointment",
    description=(
        "Create a new appointment for the authenticated business.\n\n"
        "**Validation rules:**\n"
        "- `start_time` must be before `end_time`\n"
        "- The slot must fall within configured business hours (if set)\n"
        "- `start_time` must not be in the past\n\n"
        "Optionally links to an existing `conversation_id` and/or `lead_id` for full context."
    ),
    responses={
        201: {
            "description": "Appointment created",
            "content": {"application/json": {"example": _APPT_EXAMPLE}},
        },
        400: {"model": ErrorResponse, "description": "Invalid time range or business-hours violation"},
        **_AUTH_RESPONSES,
        **_VALIDATION,
    },
)
async def create_appointment(
    appointment_data: AppointmentCreate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new appointment.

    **Requirements: 18.6, 18.1, 18.5**
    """
    service = AppointmentService(db)

    try:
        appointment = await service.create_appointment(
            tenant_id=tenant_id,
            customer_name=appointment_data.customer_name,
            customer_phone=appointment_data.customer_phone,
            customer_email=appointment_data.customer_email,
            service_type=appointment_data.service_type,
            start_time=appointment_data.start_time,
            end_time=appointment_data.end_time,
            status=appointment_data.status or "pending",
            conversation_id=appointment_data.conversation_id,
            lead_id=appointment_data.lead_id,
            calendar_event_id=appointment_data.calendar_event_id,
            notes=appointment_data.notes,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    return AppointmentResponse.model_validate(appointment)


@router.put(
    "/{appointment_id}",
    response_model=AppointmentResponse,
    summary="Update an appointment",
    description=(
        "Update an appointment's information. All fields are optional — only provided fields are updated.\n\n"
        "If `start_time` or `end_time` are updated, the same time validation rules apply as for creation.\n\n"
        "To cancel an appointment, either set `status: canceled` here or use the `DELETE` endpoint."
    ),
    responses={
        200: {"description": "Appointment updated"},
        400: {"model": ErrorResponse, "description": "Invalid time range or business-hours violation"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
        **_VALIDATION,
    },
)
async def update_appointment(
    appointment_id: UUID,
    appointment_data: AppointmentUpdate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Update an appointment's information.

    **Requirements: 18.7, 18.2, 18.5**
    """
    service = AppointmentService(db)

    try:
        appointment = await service.update_appointment(
            appointment_id=appointment_id,
            tenant_id=tenant_id,
            customer_name=appointment_data.customer_name,
            customer_phone=appointment_data.customer_phone,
            customer_email=appointment_data.customer_email,
            service_type=appointment_data.service_type,
            start_time=appointment_data.start_time,
            end_time=appointment_data.end_time,
            status=appointment_data.status,
            calendar_event_id=appointment_data.calendar_event_id,
            notes=appointment_data.notes,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )

    return AppointmentResponse.model_validate(appointment)


@router.delete(
    "/{appointment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancel / delete an appointment",
    description=(
        "Permanently delete an appointment. Returns `204 No Content` on success.\n\n"
        "**Tip:** To retain a cancelation record in history, prefer updating the status "
        "to `canceled` via the `PUT` endpoint instead."
    ),
    responses={
        204: {"description": "Appointment deleted"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
    },
)
async def delete_appointment(
    appointment_id: UUID,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Cancel (delete) an appointment.

    **Requirements: 18.6, 18.7, 18.2**
    """
    service = AppointmentService(db)
    deleted = await service.delete_appointment(
        appointment_id=appointment_id,
        tenant_id=tenant_id
    )

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )

    return None


@router.get(
    "/availability/check",
    summary="Check calendar availability",
    description=(
        "Check whether a specific time slot is available in the business's Google Calendar.\n\n"
        "Returns `available: true` when the slot is free. If Google Calendar is not connected "
        "for this business, always returns `available: true`.\n\n"
        "Both `start_time` and `end_time` must be provided in ISO 8601 format."
    ),
    responses={
        200: {
            "description": "Availability result",
            "content": {
                "application/json": {
                    "example": {
                        "available": True,
                        "start_time": "2024-07-01T14:00:00Z",
                        "end_time": "2024-07-01T15:00:00Z",
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Invalid time range"},
        **_AUTH_RESPONSES,
        503: {"model": ErrorResponse, "description": "Google Calendar API unavailable"},
    },
)
async def check_availability(
    start_time: datetime = Query(..., description="Start time to check (ISO 8601)"),
    end_time: datetime = Query(..., description="End time to check (ISO 8601)"),
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Check if a time slot is available in the business's calendar.

    **Requirements: 7.2, 18.4**
    """
    service = AppointmentService(db)

    if start_time >= end_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_time_range",
                "message": "start_time must be before end_time",
            }
        )

    try:
        is_available = await service.check_calendar_availability(
            tenant_id=tenant_id,
            start_time=start_time,
            end_time=end_time,
        )

        return {
            "available": is_available,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
        }
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "validation_error", "message": str(e)},
        )
    except GoogleCalendarAPIError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "calendar_api_error",
                "message": "Failed to check calendar availability",
                "error_detail": str(e),
            }
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "availability_check_failed",
                "message": "An unexpected error occurred while checking availability",
                "error_detail": str(e),
            }
        )
