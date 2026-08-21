"""Business service layer for profile and configuration management"""

import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache_service
from app.core.encryption import EncryptionService
from app.models.business import Business


def _business_to_dict(business: Business) -> dict:
    """
    Serialize a Business model to a plain dict suitable for caching.

    Sensitive encrypted fields (tokens) are included as-is (still encrypted);
    decryption happens at call time via ``get_decrypted_*`` helpers.
    """
    return {
        "id": str(business.id),
        "name": business.name,
        "whatsapp_phone_number": business.whatsapp_phone_number,
        "whatsapp_business_account_id": business.whatsapp_business_account_id,
        "whatsapp_access_token": business.whatsapp_access_token,
        "calendar_provider": business.calendar_provider,
        "calendar_access_token": business.calendar_access_token,
        "calendar_refresh_token": business.calendar_refresh_token,
        "calendar_token_expiry": (
            str(business.calendar_token_expiry)
            if business.calendar_token_expiry
            else None
        ),
        "business_hours": business.business_hours,
        "ai_configuration": business.ai_configuration,
        "greeting_message": business.greeting_message,
        "created_at": str(business.created_at) if business.created_at else None,
        "updated_at": str(business.updated_at) if business.updated_at else None,
    }


class BusinessService:
    """
    Service layer for business configuration management.

    Handles business profile retrieval, settings updates, and encrypted OAuth token storage.
    All operations are filtered by tenant_id to ensure multi-tenancy isolation.

    Cache strategy (Requirement 15.3):
    - GET operations check Redis first; fall through to the database on miss.
    - All write operations (update_*, set credentials) invalidate the cache for
      the affected tenant immediately after a successful commit.
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        self.encryption = EncryptionService()

    async def get_business_by_id(self, business_id: uuid.UUID) -> Optional[Business]:
        """
        Retrieve business profile by ID, with Redis cache read-through.

        Cache hit: returns a reconstructed Business-like object populated from
        the cached dict.  For callers that only need plain configuration data
        this avoids a round-trip to the database.

        Cache miss: queries the database, warms the cache, then returns the ORM
        model instance.

        Args:
            business_id: UUID of the business (tenant_id)

        Returns:
            Business model instance or None if not found.
        """
        # ---- Cache read ----
        cached = await cache_service.get_business_config(business_id)
        if cached is not None:
            # Reconstruct a lightweight Business instance from the cached dict
            # so callers receive the same interface regardless of cache state.
            business = Business()
            for field, value in cached.items():
                if hasattr(business, field):
                    setattr(business, field, value)
            return business

        # ---- Database fallback ----
        result = await self.db.execute(
            select(Business).where(Business.id == business_id)
        )
        business = result.scalar_one_or_none()

        if business is not None:
            await cache_service.set_business_config(
                business_id, _business_to_dict(business)
            )

        return business

    async def update_business_profile(
        self,
        business_id: uuid.UUID,
        name: Optional[str] = None,
        greeting_message: Optional[str] = None,
        business_hours: Optional[dict] = None,
        ai_configuration: Optional[dict] = None,
    ) -> Business:
        """
        Update business profile and settings, then invalidate the cache.

        Only updates fields that are provided (not None).

        Args:
            business_id: UUID of the business (tenant_id)
            name: Business name
            greeting_message: Custom greeting message for AI
            business_hours: Business operating hours configuration
            ai_configuration: AI behavior settings (temperature, formality, etc.)

        Returns:
            Updated Business model instance

        Raises:
            ValueError: If business not found
        """
        # Always load from the database for writes so we have an ORM-managed
        # instance with a live session (the cached object is detached).
        result = await self.db.execute(
            select(Business).where(Business.id == business_id)
        )
        business = result.scalar_one_or_none()

        if not business:
            raise ValueError(f"Business with ID {business_id} not found")

        # Update only provided fields
        if name is not None:
            business.name = name

        if greeting_message is not None:
            business.greeting_message = greeting_message

        if business_hours is not None:
            business.business_hours = business_hours

        if ai_configuration is not None:
            business.ai_configuration = ai_configuration

        await self.db.commit()
        await self.db.refresh(business)

        # ---- Cache invalidation ----
        await cache_service.invalidate_business_config(business_id)

        return business

    async def update_whatsapp_credentials(
        self,
        business_id: uuid.UUID,
        phone_number: Optional[str] = None,
        business_account_id: Optional[str] = None,
        access_token: Optional[str] = None,
    ) -> Business:
        """
        Update WhatsApp Business Platform credentials, then invalidate the cache.

        Access token is encrypted before storage using AES-256.

        Args:
            business_id: UUID of the business (tenant_id)
            phone_number: WhatsApp phone number
            business_account_id: WhatsApp Business Account ID
            access_token: WhatsApp access token (will be encrypted)

        Returns:
            Updated Business model instance

        Raises:
            ValueError: If business not found
        """
        result = await self.db.execute(
            select(Business).where(Business.id == business_id)
        )
        business = result.scalar_one_or_none()

        if not business:
            raise ValueError(f"Business with ID {business_id} not found")

        old_phone = business.whatsapp_phone_number

        if phone_number is not None:
            business.whatsapp_phone_number = phone_number

        if business_account_id is not None:
            business.whatsapp_business_account_id = business_account_id

        if access_token is not None:
            # Encrypt the access token before storing
            business.whatsapp_access_token = self.encryption.encrypt(access_token)

        await self.db.commit()
        await self.db.refresh(business)

        # ---- Cache invalidation ----
        await cache_service.invalidate_business_config(business_id)

        # If the phone number changed, also invalidate the old phone→tenant mapping
        # so webhook routing picks up the new number immediately.
        if phone_number is not None and old_phone and old_phone != phone_number:
            await cache_service.invalidate_whatsapp_phone_tenant(old_phone)

        return business

    async def update_calendar_credentials(
        self,
        business_id: uuid.UUID,
        provider: Optional[str] = None,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[str] = None,
    ) -> Business:
        """
        Update Google Calendar OAuth credentials, then invalidate the cache.

        Both access and refresh tokens are encrypted before storage using AES-256.

        Args:
            business_id: UUID of the business (tenant_id)
            provider: Calendar provider (e.g., "google")
            access_token: OAuth access token (will be encrypted)
            refresh_token: OAuth refresh token (will be encrypted)
            token_expiry: Token expiration timestamp

        Returns:
            Updated Business model instance

        Raises:
            ValueError: If business not found
        """
        result = await self.db.execute(
            select(Business).where(Business.id == business_id)
        )
        business = result.scalar_one_or_none()

        if not business:
            raise ValueError(f"Business with ID {business_id} not found")

        if provider is not None:
            business.calendar_provider = provider

        if access_token is not None:
            # Encrypt the access token before storing
            business.calendar_access_token = self.encryption.encrypt(access_token)

        if refresh_token is not None:
            # Encrypt the refresh token before storing
            business.calendar_refresh_token = self.encryption.encrypt(refresh_token)

        if token_expiry is not None:
            business.calendar_token_expiry = token_expiry

        await self.db.commit()
        await self.db.refresh(business)

        # ---- Cache invalidation ----
        await cache_service.invalidate_business_config(business_id)

        return business

    def get_decrypted_whatsapp_token(self, business: Business) -> Optional[str]:
        """
        Retrieve and decrypt WhatsApp access token.

        Args:
            business: Business model instance

        Returns:
            Decrypted access token or None if not set
        """
        if not business.whatsapp_access_token:
            return None

        return self.encryption.decrypt(business.whatsapp_access_token)

    def get_decrypted_calendar_tokens(
        self, business: Business
    ) -> tuple[Optional[str], Optional[str]]:
        """
        Retrieve and decrypt Google Calendar tokens.

        Args:
            business: Business model instance

        Returns:
            Tuple of (access_token, refresh_token), both decrypted or None if not set
        """
        access_token = None
        refresh_token = None

        if business.calendar_access_token:
            access_token = self.encryption.decrypt(business.calendar_access_token)

        if business.calendar_refresh_token:
            refresh_token = self.encryption.decrypt(business.calendar_refresh_token)

        return access_token, refresh_token
