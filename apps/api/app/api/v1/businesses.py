"""Business configuration API endpoints.

All endpoints in this router require a valid JWT Bearer token.
The `tenant_id` is extracted from the token and used to scope every
operation to the authenticated business.

Requirements: 7.1, 7.5, 7.7, 8.7, 17.1, 17.2, 17.3, 17.5, 17.6, 17.7, 18.4
"""

from datetime import datetime, timezone, timedelta
from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, get_current_tenant_id
from app.services.business_service import BusinessService
from app.services.calendar import GoogleCalendarClient, GoogleCalendarAuthError
from app.schemas.business import (
    BusinessResponse,
    BusinessUpdate,
    WhatsAppConnectionUpdate,
    CalendarConnectionUpdate,
)
from app.schemas.errors import ErrorResponse

router = APIRouter(prefix="/businesses", tags=["businesses"])

# ---------------------------------------------------------------------------
# Shared response documentation
# ---------------------------------------------------------------------------

_AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
    403: {"model": ErrorResponse, "description": "Account is inactive"},
}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "Business not found"}}
_VALIDATION = {422: {"model": ErrorResponse, "description": "Validation error"}}


@router.get(
    "/me",
    response_model=BusinessResponse,
    summary="Get current business profile",
    description=(
        "Return the full profile for the authenticated business, including connection "
        "status for WhatsApp and Google Calendar. **OAuth tokens are never exposed.**\n\n"
        "The `whatsapp_connected` and `calendar_connected` booleans are computed "
        "from the presence of credentials and can be used to gate feature availability."
    ),
    responses={
        200: {
            "description": "Business profile",
            "content": {
                "application/json": {
                    "example": {
                        "id": "223e4567-e89b-12d3-a456-426614174001",
                        "name": "Sunshine Dental Clinic",
                        "whatsapp_phone_number": "+1234567890",
                        "whatsapp_business_account_id": "1234567890",
                        "whatsapp_connected": True,
                        "calendar_provider": "google",
                        "calendar_connected": True,
                        "business_hours": {
                            "monday": {"open": "09:00", "close": "17:00", "is_closed": False},
                            "timezone": "America/Chicago",
                        },
                        "ai_configuration": {
                            "temperature": 0.7,
                            "formality": "professional",
                        },
                        "greeting_message": "Welcome to Sunshine Dental! How can we help you today?",
                        "created_at": "2024-01-15T09:00:00Z",
                        "updated_at": "2024-06-01T14:30:00Z",
                    }
                }
            },
        },
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
    },
)
async def get_my_business(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Get current business profile.

    Returns the business profile for the authenticated user's tenant.
    OAuth tokens are not exposed in the response for security.

    **Requirements: 17.3**
    """
    service = BusinessService(db)
    business = await service.get_business_by_id(tenant_id)

    if not business:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business not found",
        )

    return BusinessResponse.from_business(business)


@router.put(
    "/me",
    response_model=BusinessResponse,
    summary="Update business profile",
    description=(
        "Update the authenticated business's profile settings. All fields are optional — "
        "only the provided fields are updated.\n\n"
        "**Configurable fields:**\n"
        "- `name` — display name shown in the dashboard\n"
        "- `greeting_message` — first message the AI sends to new customers\n"
        "- `business_hours` — per-day operating hours with IANA timezone\n"
        "- `ai_configuration` — temperature (creativity), formality, max response length"
    ),
    responses={
        200: {"description": "Business profile updated"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
        **_VALIDATION,
    },
)
async def update_my_business(
    update: BusinessUpdate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Update current business profile and settings.

    Only provided fields are updated. Fields set to null are ignored.

    **Requirements: 17.6**
    """
    service = BusinessService(db)

    try:
        business = await service.update_business_profile(
            business_id=tenant_id,
            name=update.name,
            greeting_message=update.greeting_message,
            business_hours=(
                update.business_hours.model_dump(exclude_none=True)
                if update.business_hours is not None
                else None
            ),
            ai_configuration=(
                update.ai_configuration.model_dump(exclude_none=True)
                if update.ai_configuration is not None
                else None
            ),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )

    return BusinessResponse.from_business(business)


@router.post(
    "/me/connect-whatsapp",
    response_model=BusinessResponse,
    summary="Connect WhatsApp Business Platform",
    description=(
        "Store WhatsApp Business Platform credentials for the authenticated business.\n\n"
        "**Credentials required:**\n"
        "- `phone_number` — E.164 format, e.g. `+1234567890`\n"
        "- `business_account_id` — from Meta Business Manager\n"
        "- `access_token` — WhatsApp Cloud API permanent or temporary access token\n\n"
        "The access token is encrypted with **AES-256** before storage. "
        "It is never returned in API responses."
    ),
    responses={
        200: {"description": "WhatsApp credentials saved and connection status updated"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
        **_VALIDATION,
    },
)
async def connect_whatsapp(
    connection: WhatsAppConnectionUpdate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Connect WhatsApp Business Platform.

    Stores WhatsApp credentials with encrypted access token using AES-256.

    **Requirements: 8.7**
    """
    service = BusinessService(db)

    try:
        business = await service.update_whatsapp_credentials(
            business_id=tenant_id,
            phone_number=connection.phone_number,
            business_account_id=connection.business_account_id,
            access_token=connection.access_token,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )

    return BusinessResponse.from_business(business)


@router.post(
    "/me/connect-calendar",
    response_model=BusinessResponse,
    summary="Connect Google Calendar (direct token)",
    description=(
        "Store Google Calendar OAuth tokens directly. This is intended for testing "
        "or manual setup scenarios.\n\n"
        "For production use the guided OAuth flow instead: call "
        "`GET /businesses/me/calendar/authorize` which redirects the user to Google's "
        "consent screen and handles token exchange automatically.\n\n"
        "Both `access_token` and `refresh_token` are encrypted with AES-256 before storage."
    ),
    responses={
        200: {"description": "Calendar credentials saved"},
        **_AUTH_RESPONSES,
        **_NOT_FOUND,
        **_VALIDATION,
    },
)
async def connect_calendar(
    connection: CalendarConnectionUpdate,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Connect Google Calendar (direct token method - for testing or manual setup).

    Stores OAuth credentials with encrypted tokens using AES-256.
    For production, use /me/calendar/authorize endpoint instead.

    **Requirements: 8.7**
    """
    service = BusinessService(db)

    try:
        business = await service.update_calendar_credentials(
            business_id=tenant_id,
            provider=connection.provider,
            access_token=connection.access_token,
            refresh_token=connection.refresh_token,
            token_expiry=connection.token_expiry,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )

    return BusinessResponse.from_business(business)


@router.get(
    "/me/calendar/authorize",
    summary="Start Google Calendar OAuth flow",
    description=(
        "Redirect the business owner to Google's OAuth consent screen to grant "
        "calendar access.\n\n"
        "After the user approves, Google redirects to the callback endpoint "
        "`GET /businesses/me/calendar/callback` with an authorization code. "
        "The callback automatically exchanges the code for tokens and stores them.\n\n"
        "The `tenant_id` is encoded in the OAuth `state` parameter for session tracking."
    ),
    responses={
        302: {"description": "Redirect to Google OAuth consent screen"},
        **_AUTH_RESPONSES,
    },
)
async def initiate_calendar_authorization(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Initiate Google Calendar OAuth2 authorization flow.

    Redirects the business owner to Google's consent screen to grant calendar access.
    After authorization, Google redirects back to the callback endpoint with an
    authorization code.

    The tenant_id is included in the state parameter for security and session tracking.

    **Requirements: 7.1, 7.7**
    """
    async with GoogleCalendarClient(db) as calendar_client:
        redirect_uri = f"{settings.GOOGLE_REDIRECT_URI}"
        auth_url = calendar_client.get_authorization_url(tenant_id, redirect_uri)
        return RedirectResponse(url=auth_url)


@router.get(
    "/me/calendar/callback",
    summary="Google Calendar OAuth callback",
    description=(
        "Handles the redirect from Google after the user grants or denies calendar access.\n\n"
        "**Do not call this endpoint directly.** It is called by Google as the OAuth redirect URI.\n\n"
        "On success: exchanges the authorization code for access/refresh tokens, "
        "encrypts and stores them, then returns a JSON confirmation.\n\n"
        "On denial: returns `400 Bad Request` with `error_code: calendar_authorization_denied`."
    ),
    responses={
        200: {
            "description": "Calendar connected successfully",
            "content": {
                "application/json": {
                    "example": {
                        "success": True,
                        "message": "Google Calendar connected successfully",
                        "business_id": "223e4567-e89b-12d3-a456-426614174001",
                        "calendar_provider": "google",
                        "token_expires_at": "2024-12-31T23:59:59Z",
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Authorization denied or invalid state"},
        404: {"model": ErrorResponse, "description": "Business not found"},
        500: {"model": ErrorResponse, "description": "Token exchange failed"},
    },
)
async def calendar_oauth_callback(
    code: str = Query(..., description="Authorization code from Google"),
    state: str = Query(..., description="State parameter containing tenant_id"),
    error: Optional[str] = Query(None, description="Error from Google OAuth"),
    db: AsyncSession = Depends(get_db),
):
    """
    Handle Google Calendar OAuth2 callback.

    This endpoint is called by Google after the user grants or denies permission.
    It exchanges the authorization code for access and refresh tokens,
    then stores them encrypted in the database.

    **Requirements: 7.1, 7.5, 7.7, 8.7, 18.4**
    """
    # Handle OAuth denial
    if error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "calendar_authorization_denied",
                "message": "Calendar authorization was denied by user",
                "error_detail": error,
            }
        )

    # Validate state parameter
    try:
        tenant_id = UUID(state)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "invalid_state",
                "message": "Invalid state parameter. The authorization session may have expired.",
            }
        )

    business_service = BusinessService(db)

    # Verify business exists
    business = await business_service.get_business_by_id(tenant_id)
    if not business:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "business_not_found",
                "message": "Business not found",
            }
        )

    try:
        async with GoogleCalendarClient(db) as calendar_client:
            # Exchange authorization code for tokens
            access_token, refresh_token, expires_in = await calendar_client.exchange_code_for_tokens(
                code=code,
                redirect_uri=settings.GOOGLE_REDIRECT_URI,
            )

            # Calculate token expiry
            expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=expires_in)

            # Store tokens in database (encrypted)
            await business_service.update_calendar_credentials(
                business_id=tenant_id,
                provider="google",
                access_token=access_token,
                refresh_token=refresh_token,
                token_expiry=expiry.isoformat(),
            )

        return {
            "success": True,
            "message": "Google Calendar connected successfully",
            "business_id": str(tenant_id),
            "calendar_provider": "google",
            "token_expires_at": expiry.isoformat(),
        }

    except GoogleCalendarAuthError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "calendar_authorization_failed",
                "message": "Failed to complete calendar authorization",
                "error_detail": str(e),
            }
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "business_update_failed",
                "message": str(e),
            }
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "calendar_connection_failed",
                "message": "An unexpected error occurred while connecting calendar",
                "error_detail": str(e),
            }
        )
