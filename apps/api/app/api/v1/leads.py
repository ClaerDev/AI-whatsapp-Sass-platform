"""Lead management API endpoints.

All endpoints require a valid JWT Bearer token.
The `tenant_id` from the token scopes all operations to the authenticated business.

Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7
"""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_current_tenant_id
from app.services.lead_service import LeadService
from app.schemas.lead import (
    LeadCreate,
    LeadUpdate,
    LeadResponse,
    LeadListResponse,
)
from app.schemas.errors import ErrorResponse

router = APIRouter(prefix="/leads", tags=["leads"])

# ---------------------------------------------------------------------------
# Shared response documentation
# ---------------------------------------------------------------------------

_AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "Lead not found"}}
_VALIDATION = {422: {"model": ErrorResponse, "description": "Validation error"}}

_LEAD_EXAMPLE = {
    "id": "ead00000-e89b-12d3-a456-426614174000",
    "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
    "conversation_id": "aaa00000-e89b-12d3-a456-426614174000",
    "customer_name": "Alice Johnson",
    "customer_phone": "+1987654321",
    "customer_email": "alice@example.com",
    "service_interest": "Teeth whitening consultation",
    "qualification_status": "qualified",
    "notes": "Interested in booking for next month",
    "created_at": "2024-06-15T10:05:00Z",
    "updated_at": "2024-06-15T11:00:00Z",
}


@router.get(
    "",
    response_model=LeadListResponse,
    summary="List leads",
    description=(
        "Return a paginated list of leads for the authenticated business, ordered by "
        "creation date (newest first).\n\n"
        "**Qualification status values:**\n"
        "- `new` — just collected, not yet assessed\n"
        "- `qualified` — meets the criteria for follow-up\n"
        "- `contacted` — the business has made contact\n"
        "- `converted` — became a paying customer\n"
        "- `lost` — no longer interested\n\n"
        "Use `search` to filter by customer name, phone number, or email."
    ),
    responses={
        200: {
            "description": "Paginated lead list",
            "content": {
                "application/json": {
                    "example": {
                        "leads": [_LEAD_EXAMPLE],
                        "total": 15,
                        "limit": 50,
                        "offset": 0,
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Invalid qualification_status value"},
        **_AUTH_RESPONSES,
        **_VALIDATION,
    },
)
async def list_leads(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
    qualification_status: Optional[str] = Query(
        None,
        description="Filter by qualification status: new, qualified, contacted, converted, lost",
    ),
    search: Optional[str] = Query(
        None,
        description="Search by customer name, phone number, or email",
    ),
    limit: int = Query(50, ge=1, le=100, description="Page size (max 100)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
):
    """
    List leads for the current business.

    **Requirements: 13.6, 13.3**
    """
    service = LeadService(db)

    if qualification_status:
        valid_statuses = {"new", "qualified", "contacted", "converted", "lost"}
        if qualification_status not in valid_statuses:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid qualification_status. Must be one of: {', '.join(valid_statuses)}",
            )

    leads = await service.list_leads(
        tenant_id=tenant_id,
        qualification_status=qualification_status,
        search=search,
        limit=limit,
        offset=offset,
    )

    total = await service.count_leads_by_status(
        tenant_id=tenant_id,
        qualification_status=qualification_status,
    )

    return LeadListResponse(
        leads=[LeadResponse.model_validate(lead) for lead in leads],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{lead_id}",
    response_model=LeadResponse,
    summary="Get lead by ID",
    description=(
        "Return the full details for a single lead. "
        "Returns `404` if the lead does not belong to the authenticated business."
    ),
    responses={
        200: {
            "description": "Lead details",
            "content": {"application/json": {"example": _LEAD_EXAMPLE}},
        },
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
    },
)
async def get_lead(
    lead_id: UUID,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Get a specific lead by ID.

    Enforces tenant isolation.

    **Requirements: 13.6, 13.2**
    """
    service = LeadService(db)
    lead = await service.get_lead(lead_id=lead_id, tenant_id=tenant_id)

    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lead not found",
        )

    return LeadResponse.model_validate(lead)


@router.post(
    "",
    response_model=LeadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a lead",
    description=(
        "Create a new lead for the authenticated business.\n\n"
        "If a lead with the same `customer_phone` already exists for this business, "
        "the existing lead is updated instead of creating a duplicate (upsert behavior)."
    ),
    responses={
        201: {
            "description": "Lead created",
            "content": {"application/json": {"example": _LEAD_EXAMPLE}},
        },
        400: {"model": ErrorResponse, "description": "Validation or business-logic error"},
        **_AUTH_RESPONSES,
        **_VALIDATION,
    },
)
async def create_lead(
    lead_data: LeadCreate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new lead.

    **Requirements: 13.6, 13.1, 13.4**
    """
    service = LeadService(db)

    try:
        lead = await service.create_lead(
            tenant_id=tenant_id,
            customer_phone=lead_data.customer_phone,
            customer_name=lead_data.customer_name,
            customer_email=lead_data.customer_email,
            service_interest=lead_data.service_interest,
            qualification_status=lead_data.qualification_status or "new",
            conversation_id=lead_data.conversation_id,
            notes=lead_data.notes,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    return LeadResponse.model_validate(lead)


@router.put(
    "/{lead_id}",
    response_model=LeadResponse,
    summary="Update a lead",
    description=(
        "Update a lead's information. All fields are optional — only provided fields are updated.\n\n"
        "Enforces tenant isolation: only updates the lead if it belongs to the authenticated business."
    ),
    responses={
        200: {"description": "Lead updated"},
        400: {"model": ErrorResponse, "description": "Validation or business-logic error"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
        **_VALIDATION,
    },
)
async def update_lead(
    lead_id: UUID,
    lead_data: LeadUpdate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Update a lead's information.

    **Requirements: 13.7, 13.2, 13.5**
    """
    service = LeadService(db)

    try:
        lead = await service.update_lead(
            lead_id=lead_id,
            tenant_id=tenant_id,
            customer_name=lead_data.customer_name,
            customer_email=lead_data.customer_email,
            service_interest=lead_data.service_interest,
            qualification_status=lead_data.qualification_status,
            notes=lead_data.notes,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lead not found",
        )

    return LeadResponse.model_validate(lead)


@router.delete(
    "/{lead_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a lead",
    description=(
        "Permanently delete a lead. Returns `204 No Content` on success.\n\n"
        "Enforces tenant isolation: only deletes the lead if it belongs to the authenticated business."
    ),
    responses={
        204: {"description": "Lead deleted successfully"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
    },
)
async def delete_lead(
    lead_id: UUID,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Delete a lead.

    **Requirements: 13.6, 13.2**
    """
    service = LeadService(db)
    deleted = await service.delete_lead(lead_id=lead_id, tenant_id=tenant_id)

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lead not found",
        )

    return None
