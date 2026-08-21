"""Authentication API endpoints.

Provides endpoints for registering a new business, logging in, and refreshing
JWT tokens.  No authentication is required for these endpoints — they are the
entry point for acquiring credentials.

All tokens carry a ``tenant_id`` claim that scopes every subsequent request
to the authenticated business (multi-tenancy enforcement).

Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6
"""

from datetime import timedelta
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.core.deps import get_db
from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    verify_refresh_token,
)
from app.models.user import User
from app.models.business import Business
from app.schemas.auth import (
    UserCreate,
    UserLogin,
    TokenRefresh,
    LoginResponse,
    RegisterResponse,
    UserResponse,
)
from app.schemas.errors import ErrorResponse

router = APIRouter(prefix="/auth", tags=["authentication"])

# ---------------------------------------------------------------------------
# Common response documentation reused across endpoints
# ---------------------------------------------------------------------------

_400 = {400: {"model": ErrorResponse, "description": "Bad request (e.g. duplicate email)"}}
_401 = {401: {"model": ErrorResponse, "description": "Invalid credentials or expired token"}}
_403 = {403: {"model": ErrorResponse, "description": "Account is inactive"}}
_422 = {422: {"model": ErrorResponse, "description": "Validation error — see `details` for field-level errors"}}


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new business",
    description=(
        "Create a new tenant (business) and an owner user account in a single request. "
        "Returns JWT access and refresh tokens for immediate authentication.\n\n"
        "**Password requirements:** minimum 8 characters, must include at least one "
        "uppercase letter, one lowercase letter, and one digit."
    ),
    responses={
        201: {
            "description": "Business and user created successfully",
            "content": {
                "application/json": {
                    "example": {
                        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                        "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                        "token_type": "bearer",
                        "expires_in": 1800,
                        "user": {
                            "id": "123e4567-e89b-12d3-a456-426614174000",
                            "email": "owner@sunshine-dental.com",
                            "full_name": "Jane Smith",
                            "role": "business_owner",
                            "is_active": True,
                            "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
                            "created_at": "2024-01-15T09:00:00Z",
                        },
                        "business_id": "223e4567-e89b-12d3-a456-426614174001",
                        "business_name": "Sunshine Dental Clinic",
                    }
                }
            },
        },
        **_400,
        **_422,
    },
)
async def register(
    user_data: UserCreate,
    db: AsyncSession = Depends(get_db),
) -> RegisterResponse:
    """
    Register a new business and create the owner user account.

    This endpoint:
    1. Creates a new **Business** (tenant) with the provided name
    2. Creates a **User** account linked to that business
    3. Returns JWT tokens for immediate authentication

    The `tenant_id` embedded in the token equals the new business UUID,
    ensuring all subsequent requests are isolated to this business.

    **Requirements: 8.1, 8.4**
    """
    # Check if user with email already exists
    result = await db.execute(select(User).where(User.email == user_data.email))
    existing_user = result.scalar_one_or_none()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    # Create new business (tenant)
    business = Business(
        name=user_data.business_name,
        ai_configuration={
            "temperature": settings.AI_TEMPERATURE,
            "max_tokens": settings.AI_MAX_TOKENS,
        }
    )
    db.add(business)
    await db.flush()  # Get the business ID

    # Create user account linked to business
    user = User(
        email=user_data.email,
        hashed_password=get_password_hash(user_data.password),
        full_name=user_data.full_name,
        role="business_owner",
        is_active=True,
        tenant_id=business.id,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    await db.refresh(business)

    # Generate JWT tokens with tenant_id
    access_token = create_access_token(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
        email=user.email,
        role=user.role,
    )

    refresh_token = create_refresh_token(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
    )

    # Build response
    user_response = UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        tenant_id=user.tenant_id,
        created_at=user.created_at.isoformat(),
    )

    return RegisterResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user_response,
        business_id=business.id,
        business_name=business.name,
    )


@router.post(
    "/login",
    response_model=LoginResponse,
    summary="Login with email and password",
    description=(
        "Authenticate with email and password. Returns a short-lived JWT **access token** "
        "(default 30 minutes) and a longer-lived **refresh token**.\n\n"
        "Use the access token as a `Bearer` token in the `Authorization` header for all "
        "protected endpoints. When the access token expires, call `/auth/refresh` with "
        "the refresh token to obtain a new pair."
    ),
    responses={
        200: {
            "description": "Authentication successful",
            "content": {
                "application/json": {
                    "example": {
                        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                        "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                        "token_type": "bearer",
                        "expires_in": 1800,
                        "user": {
                            "id": "123e4567-e89b-12d3-a456-426614174000",
                            "email": "owner@sunshine-dental.com",
                            "full_name": "Jane Smith",
                            "role": "business_owner",
                            "is_active": True,
                            "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
                            "created_at": "2024-01-15T09:00:00Z",
                        },
                    }
                }
            },
        },
        **_401,
        **_403,
        **_422,
    },
)
async def login(
    credentials: UserLogin,
    db: AsyncSession = Depends(get_db),
) -> LoginResponse:
    """
    Authenticate user with email and password.

    Returns JWT access and refresh tokens. The access token payload includes:
    - `sub` — user UUID
    - `tenant_id` — business UUID (multi-tenancy scope)
    - `email` — user email
    - `role` — user role

    **Requirements: 8.2, 8.5**
    """
    # Find user by email
    result = await db.execute(select(User).where(User.email == credentials.email))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Verify password
    if not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Check if user is active
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    # Generate JWT tokens with tenant_id
    access_token = create_access_token(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
        email=user.email,
        role=user.role,
    )

    refresh_token = create_refresh_token(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
    )

    # Build response
    user_response = UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        tenant_id=user.tenant_id,
        created_at=user.created_at.isoformat(),
    )

    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user_response,
    )


@router.post(
    "/login/form",
    response_model=LoginResponse,
    summary="Login with OAuth2 password flow (form data)",
    description=(
        "Alternative login endpoint using the OAuth2 password grant flow. "
        "Accepts `application/x-www-form-urlencoded` with `username` (email) "
        "and `password` fields. Used by the Swagger UI **Authorize** button."
    ),
    responses={**_401, **_403, **_422},
    include_in_schema=True,
)
async def login_form(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> LoginResponse:
    """
    OAuth2 compatible login endpoint using form data.

    The OAuth2 password flow uses `username` for the email field.
    Internally delegates to the JSON login endpoint.

    **Requirements: 8.2, 8.5**
    """
    credentials = UserLogin(email=form_data.username, password=form_data.password)
    return await login(credentials, db)


@router.post(
    "/refresh",
    response_model=LoginResponse,
    summary="Refresh access token",
    description=(
        "Exchange a valid **refresh token** for a new access token and refresh token pair. "
        "Use this when the access token has expired to avoid forcing the user to log in again.\n\n"
        "Both old tokens are implicitly invalidated — store the new tokens returned in the response."
    ),
    responses={
        200: {"description": "New token pair issued successfully"},
        **_401,
        **_403,
        **_422,
    },
)
async def refresh_token(
    token_data: TokenRefresh,
    db: AsyncSession = Depends(get_db),
) -> LoginResponse:
    """
    Refresh access token using a valid refresh token.

    Verifies the refresh token signature and expiry, then issues a new
    access/refresh token pair.

    **Requirements: 8.3, 8.6**
    """
    # Verify refresh token
    payload = verify_refresh_token(token_data.refresh_token)

    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    tenant_id = payload.get("tenant_id")

    if not user_id or not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token payload",
        )

    # Get user from database
    try:
        user_uuid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID in token",
        )

    result = await db.execute(select(User).where(User.id == user_uuid))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    # Generate new tokens
    new_access_token = create_access_token(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
        email=user.email,
        role=user.role,
    )

    new_refresh_token = create_refresh_token(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
    )

    # Build response
    user_response = UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        tenant_id=user.tenant_id,
        created_at=user.created_at.isoformat(),
    )

    return LoginResponse(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user_response,
    )
