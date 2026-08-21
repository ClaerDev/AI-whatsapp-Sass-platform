"""Security utilities for authentication and authorization"""

from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid

from passlib.context import CryptContext
from jose import jwt, JWTError
from app.core.config import settings

# Password hashing context using bcrypt
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify a plain password against its hashed version.
    
    Args:
        plain_password: The plain text password to verify
        hashed_password: The bcrypt hashed password
    
    Returns:
        True if password matches, False otherwise
    """
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """
    Generate bcrypt hash for password.
    
    Args:
        password: Plain text password
    
    Returns:
        Bcrypt hashed password
    """
    return pwd_context.hash(password)


def create_access_token(
    user_id: str, 
    tenant_id: str, 
    email: str,
    role: str = "business_owner",
    expires_delta: Optional[timedelta] = None
) -> str:
    """
    Create JWT access token with tenant_id in payload.
    
    This is the primary authentication token that includes tenant isolation.
    
    Args:
        user_id: User's UUID as string
        tenant_id: Business's UUID as string (for multi-tenancy)
        email: User's email address
        role: User's role (default: business_owner)
        expires_delta: Custom expiration time, or uses default from settings
    
    Returns:
        Encoded JWT token string
    """
    if expires_delta:
        expire = datetime.now(timezone.utc).replace(tzinfo=None) + expires_delta
    else:
        expire = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode = {
        "sub": user_id,  # Subject: user ID
        "tenant_id": tenant_id,  # Critical for multi-tenancy
        "email": email,
        "role": role,
        "exp": expire,
        "iat": datetime.now(timezone.utc).replace(tzinfo=None),  # Issued at
    }
    
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def create_refresh_token(user_id: str, tenant_id: str) -> str:
    """
    Create JWT refresh token for token renewal.
    
    Refresh tokens have longer expiration and are used to obtain new access tokens.
    
    Args:
        user_id: User's UUID as string
        tenant_id: Business's UUID as string
    
    Returns:
        Encoded JWT refresh token string
    """
    # Refresh tokens last 7 days
    expire = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
    
    to_encode = {
        "sub": user_id,
        "tenant_id": tenant_id,
        "type": "refresh",
        "exp": expire,
        "iat": datetime.now(timezone.utc).replace(tzinfo=None),
    }
    
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def decode_access_token(token: str) -> Optional[dict]:
    """
    Decode and verify JWT token.
    
    Args:
        token: JWT token string
    
    Returns:
        Decoded payload dict if valid, None if invalid or expired
    """
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        return payload
    except JWTError:
        return None


def verify_refresh_token(token: str) -> Optional[dict]:
    """
    Verify refresh token and extract payload.
    
    Args:
        token: JWT refresh token string
    
    Returns:
        Decoded payload dict if valid refresh token, None otherwise
    """
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        
        # Verify this is a refresh token
        if payload.get("type") != "refresh":
            return None
            
        return payload
    except JWTError:
        return None

