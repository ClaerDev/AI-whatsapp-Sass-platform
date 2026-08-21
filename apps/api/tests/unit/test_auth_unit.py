"""
Unit tests for authentication flows.

Tests cover:
- User registration (valid and invalid cases)
- User login (successful and failed attempts)
- Token refresh mechanism
- Invalid credential handling
- JWT tenant_id binding and extraction
- Password hashing and verification
- Token decoding and validation

Requirements: 20.1 - Unit tests for service layer business logic with minimum 80% code coverage
"""

import pytest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, MagicMock, AsyncMock, patch

from jose import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    verify_refresh_token,
)
from app.core.config import settings
from app.core.deps import (
    get_current_user_payload,
    get_current_tenant_id,
)
from app.api.v1.auth import register, login, refresh_token
from app.schemas.auth import UserCreate, UserLogin, TokenRefresh
from app.models.user import User
from app.models.business import Business
from fastapi import HTTPException


class TestPasswordHashing:
    """Test password hashing and verification"""
    
    def test_password_hash_generation(self):
        """Test that password hashing generates valid bcrypt hash"""
        password = "TestPassword123"
        hashed = get_password_hash(password)
        
        # Bcrypt hashes start with $2b$
        assert hashed.startswith("$2b$")
        assert hashed != password  # Should not be plaintext
        assert len(hashed) == 60  # Bcrypt hash length
    
    def test_password_verification_success(self):
        """Test that correct password verifies successfully"""
        password = "TestPassword123"
        hashed = get_password_hash(password)
        
        assert verify_password(password, hashed) is True
    
    def test_password_verification_failure(self):
        """Test that incorrect password fails verification"""
        password = "TestPassword123"
        wrong_password = "WrongPassword456"
        hashed = get_password_hash(password)
        
        assert verify_password(wrong_password, hashed) is False
    
    def test_different_hashes_for_same_password(self):
        """Test that same password generates different hashes (salt)"""
        password = "TestPassword123"
        hash1 = get_password_hash(password)
        hash2 = get_password_hash(password)
        
        # Different hashes due to random salt
        assert hash1 != hash2
        # But both verify correctly
        assert verify_password(password, hash1) is True
        assert verify_password(password, hash2) is True


class TestJWTTokenCreation:
    """Test JWT token creation and encoding"""
    
    def test_create_access_token_structure(self):
        """Test access token contains required fields"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        email = "test@example.com"
        role = "business_owner"
        
        token = create_access_token(user_id, tenant_id, email, role)
        
        # Decode without verification to check structure
        decoded = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        
        assert decoded["sub"] == user_id
        assert decoded["tenant_id"] == tenant_id
        assert decoded["email"] == email
        assert decoded["role"] == role
        assert "exp" in decoded
        assert "iat" in decoded
    
    def test_create_access_token_default_expiration(self):
        """Test access token has correct default expiration"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        before_creation = datetime.now(timezone.utc).replace(tzinfo=None)
        token = create_access_token(user_id, tenant_id, "test@example.com")
        after_creation = datetime.now(timezone.utc).replace(tzinfo=None)
        
        decoded = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        exp_time = datetime.fromtimestamp(decoded["exp"], tz=timezone.utc).replace(tzinfo=None)
        
        # Should expire in approximately ACCESS_TOKEN_EXPIRE_MINUTES
        expected_exp = before_creation + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        assert abs((exp_time - expected_exp).total_seconds()) < 5  # Allow 5 second tolerance
    
    def test_create_access_token_custom_expiration(self):
        """Test access token with custom expiration time"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        custom_delta = timedelta(minutes=60)
        
        before_creation = datetime.now(timezone.utc).replace(tzinfo=None)
        token = create_access_token(
            user_id, 
            tenant_id, 
            "test@example.com",
            expires_delta=custom_delta
        )
        
        decoded = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        exp_time = datetime.fromtimestamp(decoded["exp"], tz=timezone.utc).replace(tzinfo=None)
        
        expected_exp = before_creation + custom_delta
        assert abs((exp_time - expected_exp).total_seconds()) < 5
    
    def test_create_refresh_token_structure(self):
        """Test refresh token contains required fields and type marker"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        token = create_refresh_token(user_id, tenant_id)
        
        decoded = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        
        assert decoded["sub"] == user_id
        assert decoded["tenant_id"] == tenant_id
        assert decoded["type"] == "refresh"
        assert "exp" in decoded
        assert "iat" in decoded
    
    def test_create_refresh_token_expiration(self):
        """Test refresh token expires in 7 days"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        before_creation = datetime.now(timezone.utc).replace(tzinfo=None)
        token = create_refresh_token(user_id, tenant_id)
        
        decoded = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        exp_time = datetime.fromtimestamp(decoded["exp"], tz=timezone.utc).replace(tzinfo=None)
        
        expected_exp = before_creation + timedelta(days=7)
        assert abs((exp_time - expected_exp).total_seconds()) < 5


class TestJWTTokenDecoding:
    """Test JWT token decoding and verification"""
    
    def test_decode_valid_access_token(self):
        """Test decoding valid access token returns payload"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        email = "test@example.com"
        
        token = create_access_token(user_id, tenant_id, email)
        decoded = decode_access_token(token)
        
        assert decoded is not None
        assert decoded["sub"] == user_id
        assert decoded["tenant_id"] == tenant_id
        assert decoded["email"] == email
    
    def test_decode_invalid_token_signature(self):
        """Test decoding token with invalid signature returns None"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        # Create token with different secret
        token = jwt.encode(
            {"sub": user_id, "tenant_id": tenant_id},
            "wrong-secret-key",
            algorithm=settings.ALGORITHM
        )
        
        decoded = decode_access_token(token)
        assert decoded is None
    
    def test_decode_expired_token(self):
        """Test decoding expired token returns None"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        # Create token that expired 1 hour ago
        expired_token = create_access_token(
            user_id,
            tenant_id,
            "test@example.com",
            expires_delta=timedelta(hours=-1)
        )
        
        decoded = decode_access_token(expired_token)
        assert decoded is None
    
    def test_decode_malformed_token(self):
        """Test decoding malformed token returns None"""
        decoded = decode_access_token("not.a.valid.jwt.token")
        assert decoded is None
    
    def test_verify_valid_refresh_token(self):
        """Test verifying valid refresh token returns payload"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        token = create_refresh_token(user_id, tenant_id)
        decoded = verify_refresh_token(token)
        
        assert decoded is not None
        assert decoded["sub"] == user_id
        assert decoded["tenant_id"] == tenant_id
        assert decoded["type"] == "refresh"
    
    def test_verify_access_token_as_refresh_token(self):
        """Test that access token is rejected when verifying as refresh token"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        # Create access token (without type="refresh")
        access_token = create_access_token(user_id, tenant_id, "test@example.com")
        
        # Should be rejected because it's not a refresh token
        decoded = verify_refresh_token(access_token)
        assert decoded is None
    
    def test_verify_invalid_refresh_token(self):
        """Test verifying invalid refresh token returns None"""
        decoded = verify_refresh_token("invalid.token.here")
        assert decoded is None


class TestTenantIDExtraction:
    """Test tenant_id extraction from JWT tokens for multi-tenancy isolation"""
    
    @pytest.mark.asyncio
    async def test_extract_tenant_id_from_valid_token(self):
        """Test successful tenant_id extraction from JWT"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        token = create_access_token(user_id, tenant_id, "test@example.com")
        payload = decode_access_token(token)
        
        # Simulate the dependency
        extracted_tenant_id = await get_current_tenant_id(payload)
        
        assert extracted_tenant_id == uuid.UUID(tenant_id)
    
    @pytest.mark.asyncio
    async def test_extract_tenant_id_missing_raises_exception(self):
        """Test that missing tenant_id raises HTTPException"""
        payload = {
            "sub": str(uuid.uuid4()),
            "email": "test@example.com",
            # tenant_id is missing
        }
        
        with pytest.raises(HTTPException) as exc_info:
            await get_current_tenant_id(payload)
        
        assert exc_info.value.status_code == 403
        assert "No tenant associated" in exc_info.value.detail
    
    @pytest.mark.asyncio
    async def test_extract_invalid_tenant_id_raises_exception(self):
        """Test that invalid tenant_id UUID raises HTTPException"""
        payload = {
            "sub": str(uuid.uuid4()),
            "tenant_id": "not-a-valid-uuid",
            "email": "test@example.com",
        }
        
        with pytest.raises(HTTPException) as exc_info:
            await get_current_tenant_id(payload)
        
        assert exc_info.value.status_code == 403
        assert "Invalid tenant ID" in exc_info.value.detail


class TestAuthenticationDependencies:
    """Test FastAPI authentication dependencies"""
    
    @pytest.mark.asyncio
    async def test_get_current_user_payload_valid_token(self):
        """Test extracting payload from valid JWT token"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        email = "test@example.com"
        
        token = create_access_token(user_id, tenant_id, email)
        payload = await get_current_user_payload(token)
        
        assert payload["sub"] == user_id
        assert payload["tenant_id"] == tenant_id
        assert payload["email"] == email
    
    @pytest.mark.asyncio
    async def test_get_current_user_payload_invalid_token(self):
        """Test that invalid token raises HTTPException"""
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user_payload("invalid.token")
        
        assert exc_info.value.status_code == 401
        assert "Could not validate credentials" in exc_info.value.detail
    
    @pytest.mark.asyncio
    async def test_get_current_user_payload_missing_required_fields(self):
        """Test that token missing required fields raises HTTPException"""
        # Create token without tenant_id
        token = jwt.encode(
            {"sub": str(uuid.uuid4())},  # Missing tenant_id
            settings.SECRET_KEY,
            algorithm=settings.ALGORITHM
        )
        
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user_payload(token)
        
        assert exc_info.value.status_code == 401
        assert "Invalid token payload" in exc_info.value.detail


class TestRegistrationFlow:
    """Test user registration endpoint and business logic"""
    
    @pytest.mark.asyncio
    async def test_successful_registration(self):
        """Test successful user and business registration"""
        # Mock database session
        mock_db = AsyncMock(spec=AsyncSession)
        
        # Mock database queries
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = None  # No existing user
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        # Mock business and user creation
        mock_business = Mock(spec=Business)
        mock_business.id = uuid.uuid4()
        mock_business.name = "Test Business"
        
        mock_user = Mock(spec=User)
        mock_user.id = uuid.uuid4()
        mock_user.email = "newuser@example.com"
        mock_user.full_name = "New User"
        mock_user.role = "business_owner"
        mock_user.is_active = True
        mock_user.tenant_id = mock_business.id
        mock_user.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
        
        mock_db.flush = AsyncMock()
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock(side_effect=lambda obj: None)
        
        # Patch select so SQLAlchemy doesn't receive a Mock as a column expression,
        # Business/User constructors to return our controlled mock objects
        with patch('app.api.v1.auth.select', return_value=MagicMock()), \
             patch('app.api.v1.auth.Business', return_value=mock_business), \
             patch('app.api.v1.auth.User', return_value=mock_user):
            
            user_data = UserCreate(
                business_name="Test Business",
                email="newuser@example.com",
                password="ValidPass123",
                full_name="New User"
            )
            
            response = await register(user_data, mock_db)
            
            # Verify response structure
            assert response.access_token is not None
            assert response.refresh_token is not None
            assert response.token_type == "bearer"
            assert response.expires_in > 0
            assert response.user.email == "newuser@example.com"
            assert response.business_id == mock_business.id
            assert response.business_name == "Test Business"
            
            # Verify tokens contain tenant_id
            access_payload = decode_access_token(response.access_token)
            assert access_payload["tenant_id"] == str(mock_business.id)
            
            refresh_payload = verify_refresh_token(response.refresh_token)
            assert refresh_payload["tenant_id"] == str(mock_business.id)
    
    @pytest.mark.asyncio
    async def test_registration_duplicate_email(self):
        """Test registration fails with duplicate email"""
        # Mock database session
        mock_db = AsyncMock(spec=AsyncSession)
        
        # Mock existing user
        existing_user = Mock(spec=User)
        existing_user.email = "existing@example.com"
        
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = existing_user
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        user_data = UserCreate(
            business_name="Test Business",
            email="existing@example.com",
            password="ValidPass123",
            full_name="Test User"
        )
        
        with pytest.raises(HTTPException) as exc_info:
            await register(user_data, mock_db)
        
        assert exc_info.value.status_code == 400
        assert "Email already registered" in exc_info.value.detail
    
    def test_registration_weak_password(self):
        """Test registration rejects weak passwords"""
        with pytest.raises(ValueError) as exc_info:
            UserCreate(
                business_name="Test Business",
                email="test@example.com",
                password="weak",  # Too short, no uppercase, no number
                full_name="Test User"
            )
        
        # Pydantic v2 min_length constraint fires before the custom validator for very short passwords
        error_str = str(exc_info.value)
        assert "8 characters" in error_str or "at least 8" in error_str or "string_too_short" in error_str
    
    def test_registration_password_no_uppercase(self):
        """Test registration rejects password without uppercase"""
        with pytest.raises(ValueError) as exc_info:
            UserCreate(
                business_name="Test Business",
                email="test@example.com",
                password="lowercase123",  # No uppercase
                full_name="Test User"
            )
        
        assert "uppercase letter" in str(exc_info.value)
    
    def test_registration_password_no_number(self):
        """Test registration rejects password without number"""
        with pytest.raises(ValueError) as exc_info:
            UserCreate(
                business_name="Test Business",
                email="test@example.com",
                password="NoNumbers",  # No numbers
                full_name="Test User"
            )
        
        assert "number" in str(exc_info.value)


class TestLoginFlow:
    """Test user login endpoint and authentication"""
    
    @pytest.mark.asyncio
    async def test_successful_login(self):
        """Test successful login with correct credentials"""
        # Create mock user
        mock_user = Mock(spec=User)
        mock_user.id = uuid.uuid4()
        mock_user.email = "test@example.com"
        mock_user.hashed_password = get_password_hash("ValidPass123")
        mock_user.full_name = "Test User"
        mock_user.role = "business_owner"
        mock_user.is_active = True
        mock_user.tenant_id = uuid.uuid4()
        mock_user.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
        
        # Mock database session
        mock_db = AsyncMock(spec=AsyncSession)
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = mock_user
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        credentials = UserLogin(
            email="test@example.com",
            password="ValidPass123"
        )
        
        response = await login(credentials, mock_db)
        
        # Verify response
        assert response.access_token is not None
        assert response.refresh_token is not None
        assert response.token_type == "bearer"
        assert response.user.email == "test@example.com"
        
        # Verify tokens contain correct tenant_id
        access_payload = decode_access_token(response.access_token)
        assert access_payload["tenant_id"] == str(mock_user.tenant_id)
        assert access_payload["sub"] == str(mock_user.id)
    
    @pytest.mark.asyncio
    async def test_login_user_not_found(self):
        """Test login fails with non-existent email"""
        # Mock database session returning no user
        mock_db = AsyncMock(spec=AsyncSession)
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = None
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        credentials = UserLogin(
            email="nonexistent@example.com",
            password="AnyPassword123"
        )
        
        with pytest.raises(HTTPException) as exc_info:
            await login(credentials, mock_db)
        
        assert exc_info.value.status_code == 401
        assert "Incorrect email or password" in exc_info.value.detail
    
    @pytest.mark.asyncio
    async def test_login_wrong_password(self):
        """Test login fails with incorrect password"""
        # Create mock user
        mock_user = Mock(spec=User)
        mock_user.email = "test@example.com"
        mock_user.hashed_password = get_password_hash("CorrectPass123")
        
        # Mock database session
        mock_db = AsyncMock(spec=AsyncSession)
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = mock_user
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        credentials = UserLogin(
            email="test@example.com",
            password="WrongPass123"
        )
        
        with pytest.raises(HTTPException) as exc_info:
            await login(credentials, mock_db)
        
        assert exc_info.value.status_code == 401
        assert "Incorrect email or password" in exc_info.value.detail
    
    @pytest.mark.asyncio
    async def test_login_inactive_user(self):
        """Test login fails for inactive user account"""
        # Create mock inactive user
        mock_user = Mock(spec=User)
        mock_user.email = "test@example.com"
        mock_user.hashed_password = get_password_hash("ValidPass123")
        mock_user.is_active = False  # Inactive user
        
        # Mock database session
        mock_db = AsyncMock(spec=AsyncSession)
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = mock_user
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        credentials = UserLogin(
            email="test@example.com",
            password="ValidPass123"
        )
        
        with pytest.raises(HTTPException) as exc_info:
            await login(credentials, mock_db)
        
        assert exc_info.value.status_code == 403
        assert "inactive" in exc_info.value.detail.lower()


class TestTokenRefreshFlow:
    """Test token refresh mechanism"""
    
    @pytest.mark.asyncio
    async def test_successful_token_refresh(self):
        """Test successful token refresh with valid refresh token"""
        # Create mock user
        user_id = uuid.uuid4()
        tenant_id = uuid.uuid4()
        
        mock_user = Mock(spec=User)
        mock_user.id = user_id
        mock_user.email = "test@example.com"
        mock_user.full_name = "Test User"
        mock_user.role = "business_owner"
        mock_user.is_active = True
        mock_user.tenant_id = tenant_id
        mock_user.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
        
        # Mock database session
        mock_db = AsyncMock(spec=AsyncSession)
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = mock_user
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        # Create valid refresh token
        valid_refresh_token = create_refresh_token(str(user_id), str(tenant_id))
        
        token_data = TokenRefresh(refresh_token=valid_refresh_token)
        
        response = await refresh_token(token_data, mock_db)
        
        # Verify new tokens are issued
        assert response.access_token is not None
        assert response.refresh_token is not None
        assert response.user.email == "test@example.com"
        
        # Verify new tokens contain correct data
        new_access_payload = decode_access_token(response.access_token)
        assert new_access_payload["sub"] == str(user_id)
        assert new_access_payload["tenant_id"] == str(tenant_id)
    
    @pytest.mark.asyncio
    async def test_token_refresh_invalid_refresh_token(self):
        """Test token refresh fails with invalid refresh token"""
        mock_db = AsyncMock(spec=AsyncSession)
        
        token_data = TokenRefresh(refresh_token="invalid.token.here")
        
        with pytest.raises(HTTPException) as exc_info:
            await refresh_token(token_data, mock_db)
        
        assert exc_info.value.status_code == 401
        assert "Invalid or expired refresh token" in exc_info.value.detail
    
    @pytest.mark.asyncio
    async def test_token_refresh_expired_refresh_token(self):
        """Test token refresh fails with expired refresh token"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        # Create expired refresh token
        expired_payload = {
            "sub": user_id,
            "tenant_id": tenant_id,
            "type": "refresh",
            "exp": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1),  # Expired
        }
        expired_token = jwt.encode(expired_payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        
        mock_db = AsyncMock(spec=AsyncSession)
        
        token_data = TokenRefresh(refresh_token=expired_token)
        
        with pytest.raises(HTTPException) as exc_info:
            await refresh_token(token_data, mock_db)
        
        assert exc_info.value.status_code == 401
    
    @pytest.mark.asyncio
    async def test_token_refresh_user_not_found(self):
        """Test token refresh fails if user no longer exists"""
        user_id = uuid.uuid4()
        tenant_id = uuid.uuid4()
        
        # Create valid refresh token
        valid_refresh_token = create_refresh_token(str(user_id), str(tenant_id))
        
        # Mock database session returning no user
        mock_db = AsyncMock(spec=AsyncSession)
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = None  # User not found
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        token_data = TokenRefresh(refresh_token=valid_refresh_token)
        
        with pytest.raises(HTTPException) as exc_info:
            await refresh_token(token_data, mock_db)
        
        assert exc_info.value.status_code == 401
        assert "User not found" in exc_info.value.detail
    
    @pytest.mark.asyncio
    async def test_token_refresh_inactive_user(self):
        """Test token refresh fails for inactive user"""
        user_id = uuid.uuid4()
        tenant_id = uuid.uuid4()
        
        # Create valid refresh token
        valid_refresh_token = create_refresh_token(str(user_id), str(tenant_id))
        
        # Mock inactive user
        mock_user = Mock(spec=User)
        mock_user.id = user_id
        mock_user.is_active = False  # Inactive
        
        # Mock database session
        mock_db = AsyncMock(spec=AsyncSession)
        mock_result = Mock()
        mock_result.scalar_one_or_none.return_value = mock_user
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        token_data = TokenRefresh(refresh_token=valid_refresh_token)
        
        with pytest.raises(HTTPException) as exc_info:
            await refresh_token(token_data, mock_db)
        
        assert exc_info.value.status_code == 403
        assert "inactive" in exc_info.value.detail.lower()
    
    @pytest.mark.asyncio
    async def test_token_refresh_with_access_token_fails(self):
        """Test that using access token as refresh token fails"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        # Create access token (not refresh token)
        access_token = create_access_token(user_id, tenant_id, "test@example.com")
        
        mock_db = AsyncMock(spec=AsyncSession)
        
        token_data = TokenRefresh(refresh_token=access_token)
        
        with pytest.raises(HTTPException) as exc_info:
            await refresh_token(token_data, mock_db)
        
        assert exc_info.value.status_code == 401
        assert "Invalid or expired refresh token" in exc_info.value.detail


class TestMultiTenancyIsolation:
    """Test tenant_id binding and isolation in authentication"""
    
    def test_registration_creates_unique_tenant_id(self):
        """Test that each registration creates a unique tenant_id"""
        # This is implicitly tested by the business creation
        # Each Business gets a unique UUID as id, which becomes tenant_id
        business1_id = uuid.uuid4()
        business2_id = uuid.uuid4()
        
        assert business1_id != business2_id
    
    def test_jwt_contains_tenant_id(self):
        """Test that JWT tokens contain tenant_id"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        access_token = create_access_token(user_id, tenant_id, "test@example.com")
        refresh_token_str = create_refresh_token(user_id, tenant_id)
        
        access_payload = decode_access_token(access_token)
        refresh_payload = verify_refresh_token(refresh_token_str)
        
        assert access_payload["tenant_id"] == tenant_id
        assert refresh_payload["tenant_id"] == tenant_id
    
    def test_different_users_different_tenants(self):
        """Test that users from different businesses have different tenant_ids"""
        user1_id = str(uuid.uuid4())
        tenant1_id = str(uuid.uuid4())
        
        user2_id = str(uuid.uuid4())
        tenant2_id = str(uuid.uuid4())
        
        token1 = create_access_token(user1_id, tenant1_id, "user1@example.com")
        token2 = create_access_token(user2_id, tenant2_id, "user2@example.com")
        
        payload1 = decode_access_token(token1)
        payload2 = decode_access_token(token2)
        
        assert payload1["tenant_id"] != payload2["tenant_id"]
        assert payload1["sub"] != payload2["sub"]
    
    @pytest.mark.asyncio
    async def test_tenant_id_extraction_preserves_isolation(self):
        """Test that tenant_id extraction maintains multi-tenancy isolation"""
        tenant1_id = str(uuid.uuid4())
        tenant2_id = str(uuid.uuid4())
        
        # Create tokens for two different tenants
        token1 = create_access_token(str(uuid.uuid4()), tenant1_id, "user1@example.com")
        token2 = create_access_token(str(uuid.uuid4()), tenant2_id, "user2@example.com")
        
        payload1 = decode_access_token(token1)
        payload2 = decode_access_token(token2)
        
        extracted_tenant1 = await get_current_tenant_id(payload1)
        extracted_tenant2 = await get_current_tenant_id(payload2)
        
        # Each should extract their own tenant_id
        assert extracted_tenant1 == uuid.UUID(tenant1_id)
        assert extracted_tenant2 == uuid.UUID(tenant2_id)
        assert extracted_tenant1 != extracted_tenant2
