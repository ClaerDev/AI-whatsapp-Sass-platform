"""Dependency injection for FastAPI endpoints"""

from typing import AsyncGenerator
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.security import decode_access_token
from app.db.session import get_db as get_database_session
from app.models.user import User

# OAuth2 password bearer for JWT authentication
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Get database session dependency.
    
    This is the primary database dependency for all endpoints.
    """
    async for session in get_database_session():
        yield session


async def get_current_user_payload(token: str = Depends(oauth2_scheme)) -> dict:
    """
    Decode and verify JWT token, returning the payload.
    
    This is the base authentication dependency that extracts user info from JWT.
    
    Args:
        token: JWT token from Authorization header
    
    Returns:
        Decoded JWT payload containing user_id, tenant_id, email, role
    
    Raises:
        HTTPException: 401 if token is invalid or expired
    """
    payload = decode_access_token(token)

    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Verify required fields are present
    if not payload.get("sub") or not payload.get("tenant_id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


async def get_current_user(
    payload: dict = Depends(get_current_user_payload),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Get current authenticated user from database.
    
    Verifies the user exists and is active.
    
    Args:
        payload: JWT payload from get_current_user_payload
        db: Database session
    
    Returns:
        User model instance
    
    Raises:
        HTTPException: 401 if user not found or inactive
    """
    user_id = payload.get("sub")
    
    try:
        user_uuid = uuid.UUID(user_id)
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID in token",
        )
    
    result = await db.execute(select(User).where(User.id == user_uuid))
    user = result.scalar_one_or_none()
    
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )
    
    return user


async def get_current_tenant_id(payload: dict = Depends(get_current_user_payload)) -> uuid.UUID:
    """
    Extract tenant_id from JWT token.
    
    This is the critical dependency for multi-tenancy enforcement.
    All protected endpoints should use this to ensure data isolation.
    
    Args:
        payload: JWT payload from get_current_user_payload
    
    Returns:
        Tenant UUID for filtering database queries
    
    Raises:
        HTTPException: 403 if tenant_id is missing
    """
    tenant_id = payload.get("tenant_id")
    
    if not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tenant associated with user",
        )
    
    try:
        return uuid.UUID(tenant_id)
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid tenant ID in token",
        )


async def require_role(required_role: str):
    """
    Dependency factory for role-based access control.
    
    Usage:
        @app.get("/admin")
        async def admin_route(user: User = Depends(require_role("admin"))):
            ...
    
    Args:
        required_role: Required role string (e.g., "admin", "business_owner")
    
    Returns:
        Dependency function that checks user role
    """
    async def role_checker(payload: dict = Depends(get_current_user_payload)) -> dict:
        user_role = payload.get("role")
        if user_role != required_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires {required_role} role",
            )
        return payload
    
    return role_checker
