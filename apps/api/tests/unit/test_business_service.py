"""Unit tests for business service layer

Tests business profile retrieval, settings updates, and encrypted OAuth token storage.
"""

import pytest
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.business_service import BusinessService, EncryptionService
from app.models.business import Business


class TestEncryptionService:
    """Test encryption and decryption of sensitive data"""

    def test_encrypt_decrypt_roundtrip(self):
        """Test that encrypted data can be decrypted back to original"""
        service = EncryptionService()
        plaintext = "test_access_token_12345"
        
        encrypted = service.encrypt(plaintext)
        decrypted = service.decrypt(encrypted)
        
        assert decrypted == plaintext
        assert encrypted != plaintext  # Verify it was actually encrypted

    def test_encrypt_empty_string(self):
        """Test encryption of empty string"""
        service = EncryptionService()
        encrypted = service.encrypt("")
        
        assert encrypted == ""

    def test_decrypt_empty_string(self):
        """Test decryption of empty string"""
        service = EncryptionService()
        decrypted = service.decrypt("")
        
        assert decrypted == ""

    def test_decrypt_invalid_data(self):
        """Test that invalid encrypted data returns empty string"""
        service = EncryptionService()
        # Try to decrypt obviously invalid data
        decrypted = service.decrypt("not_valid_encrypted_data")
        
        assert decrypted == ""


@pytest.mark.skip(reason="Requires live PostgreSQL database (integration test)")
class TestBusinessService:
    """Test business service layer operations"""

    @pytest.fixture
    async def sample_business(self, db_session: AsyncSession) -> Business:
        """Create a sample business for testing"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            greeting_message="Welcome to Test Business!",
            business_hours={
                "monday": {"open": "09:00", "close": "17:00"},
                "friday": {"open": "09:00", "close": "15:00"},
                "timezone": "America/New_York"
            },
            ai_configuration={
                "temperature": 0.7,
                "formality": "professional"
            }
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)
        return business

    @pytest.mark.asyncio
    async def test_get_business_by_id(self, db_session: AsyncSession, sample_business: Business):
        """Test retrieving business by ID"""
        service = BusinessService(db_session)
        
        retrieved = await service.get_business_by_id(sample_business.id)
        
        assert retrieved is not None
        assert retrieved.id == sample_business.id
        assert retrieved.name == "Test Business"

    @pytest.mark.asyncio
    async def test_get_business_by_invalid_id(self, db_session: AsyncSession):
        """Test retrieving business with non-existent ID returns None"""
        service = BusinessService(db_session)
        
        random_id = uuid.uuid4()
        retrieved = await service.get_business_by_id(random_id)
        
        assert retrieved is None

    @pytest.mark.asyncio
    async def test_update_business_profile_name(self, db_session: AsyncSession, sample_business: Business):
        """Test updating business name"""
        service = BusinessService(db_session)
        
        updated = await service.update_business_profile(
            business_id=sample_business.id,
            name="Updated Business Name"
        )
        
        assert updated.name == "Updated Business Name"
        assert updated.greeting_message == sample_business.greeting_message  # Unchanged

    @pytest.mark.asyncio
    async def test_update_business_profile_greeting(self, db_session: AsyncSession, sample_business: Business):
        """Test updating greeting message"""
        service = BusinessService(db_session)
        
        new_greeting = "Hello! How can we help you today?"
        updated = await service.update_business_profile(
            business_id=sample_business.id,
            greeting_message=new_greeting
        )
        
        assert updated.greeting_message == new_greeting
        assert updated.name == sample_business.name  # Unchanged

    @pytest.mark.asyncio
    async def test_update_business_hours(self, db_session: AsyncSession, sample_business: Business):
        """Test updating business hours"""
        service = BusinessService(db_session)
        
        new_hours = {
            "monday": {"open": "08:00", "close": "18:00"},
            "tuesday": {"open": "08:00", "close": "18:00"},
            "timezone": "America/Los_Angeles"
        }
        
        updated = await service.update_business_profile(
            business_id=sample_business.id,
            business_hours=new_hours
        )
        
        assert updated.business_hours == new_hours

    @pytest.mark.asyncio
    async def test_update_ai_configuration(self, db_session: AsyncSession, sample_business: Business):
        """Test updating AI configuration"""
        service = BusinessService(db_session)
        
        new_config = {
            "temperature": 0.9,
            "formality": "casual",
            "max_response_length": 300
        }
        
        updated = await service.update_business_profile(
            business_id=sample_business.id,
            ai_configuration=new_config
        )
        
        assert updated.ai_configuration == new_config

    @pytest.mark.asyncio
    async def test_update_nonexistent_business_raises_error(self, db_session: AsyncSession):
        """Test updating non-existent business raises ValueError"""
        service = BusinessService(db_session)
        
        random_id = uuid.uuid4()
        
        with pytest.raises(ValueError, match=f"Business with ID {random_id} not found"):
            await service.update_business_profile(
                business_id=random_id,
                name="Test"
            )

    @pytest.mark.asyncio
    async def test_update_whatsapp_credentials_with_encryption(self, db_session: AsyncSession, sample_business: Business):
        """Test WhatsApp credentials are encrypted when stored"""
        service = BusinessService(db_session)
        
        access_token = "test_whatsapp_token_secret"
        
        updated = await service.update_whatsapp_credentials(
            business_id=sample_business.id,
            phone_number="+9876543210",
            business_account_id="WABA_12345",
            access_token=access_token
        )
        
        # Verify fields are updated
        assert updated.whatsapp_phone_number == "+9876543210"
        assert updated.whatsapp_business_account_id == "WABA_12345"
        
        # Verify token is encrypted (not stored as plaintext)
        assert updated.whatsapp_access_token != access_token
        
        # Verify we can decrypt it back
        decrypted = service.get_decrypted_whatsapp_token(updated)
        assert decrypted == access_token

    @pytest.mark.asyncio
    async def test_update_calendar_credentials_with_encryption(self, db_session: AsyncSession, sample_business: Business):
        """Test calendar credentials are encrypted when stored"""
        service = BusinessService(db_session)
        
        access_token = "google_access_token_secret"
        refresh_token = "google_refresh_token_secret"
        
        updated = await service.update_calendar_credentials(
            business_id=sample_business.id,
            provider="google",
            access_token=access_token,
            refresh_token=refresh_token,
            token_expiry="2024-12-31T23:59:59"
        )
        
        # Verify fields are updated
        assert updated.calendar_provider == "google"
        assert updated.calendar_token_expiry == "2024-12-31T23:59:59"
        
        # Verify tokens are encrypted
        assert updated.calendar_access_token != access_token
        assert updated.calendar_refresh_token != refresh_token
        
        # Verify we can decrypt them back
        decrypted_access, decrypted_refresh = service.get_decrypted_calendar_tokens(updated)
        assert decrypted_access == access_token
        assert decrypted_refresh == refresh_token

    @pytest.mark.asyncio
    async def test_get_decrypted_whatsapp_token_returns_none_when_not_set(self, db_session: AsyncSession, sample_business: Business):
        """Test decrypted WhatsApp token returns None when not configured"""
        service = BusinessService(db_session)
        
        decrypted = service.get_decrypted_whatsapp_token(sample_business)
        
        assert decrypted is None

    @pytest.mark.asyncio
    async def test_get_decrypted_calendar_tokens_returns_none_when_not_set(self, db_session: AsyncSession, sample_business: Business):
        """Test decrypted calendar tokens return None when not configured"""
        service = BusinessService(db_session)
        
        access_token, refresh_token = service.get_decrypted_calendar_tokens(sample_business)
        
        assert access_token is None
        assert refresh_token is None

    @pytest.mark.asyncio
    async def test_partial_update_only_changes_specified_fields(self, db_session: AsyncSession, sample_business: Business):
        """Test that only explicitly provided fields are updated"""
        service = BusinessService(db_session)
        
        original_name = sample_business.name
        original_hours = sample_business.business_hours
        
        # Only update greeting message
        updated = await service.update_business_profile(
            business_id=sample_business.id,
            greeting_message="New greeting only"
        )
        
        # Name and hours should remain unchanged
        assert updated.name == original_name
        assert updated.business_hours == original_hours
        assert updated.greeting_message == "New greeting only"
