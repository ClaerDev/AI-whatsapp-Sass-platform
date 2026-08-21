"""
Unit tests for the Redis cache service (Task 29.1).

Tests cover:
- Cache hit / miss / invalidation for business configuration
- Cache hit / miss / invalidation for WhatsApp phone→tenant mapping
- Graceful degradation when Redis is unavailable
- Key namespacing ensures tenant isolation
- TTL configuration is respected

All Redis interactions are mocked so these tests run without a live Redis instance.

Requirements: 15.3
"""

import json
import uuid
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from app.core.cache import (
    NAMESPACE_BUSINESS_CONFIG,
    NAMESPACE_WHATSAPP_PHONE_TENANT,
    CacheService,
    _build_key,
    business_config_key,
    cache_delete,
    cache_get,
    cache_set,
    whatsapp_phone_tenant_key,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def reset_global_redis_client():
    """
    Reset the module-level _redis_client to None before each test so that
    get_redis_client() does not return a stale mock from a previous test.
    """
    import app.core.cache as cache_module

    original = cache_module._redis_client
    cache_module._redis_client = None
    yield
    cache_module._redis_client = original


def make_mock_redis(
    get_return: Optional[str] = None,
    set_ok: bool = True,
    delete_return: int = 1,
) -> AsyncMock:
    """
    Build an AsyncMock that behaves like an ``aioredis.Redis`` client.

    Parameters
    ----------
    get_return:
        Value returned by ``client.get(key)``.  Pass None to simulate a miss.
    set_ok:
        Whether ``client.set(...)`` succeeds (True) or raises (False).
    delete_return:
        Number of keys deleted returned by ``client.delete(key)``.
    """
    mock = AsyncMock()
    mock.ping = AsyncMock(return_value=True)
    mock.get = AsyncMock(return_value=get_return)
    mock.delete = AsyncMock(return_value=delete_return)

    if set_ok:
        mock.set = AsyncMock(return_value=True)
    else:
        mock.set = AsyncMock(side_effect=Exception("Redis write error"))

    return mock


# ---------------------------------------------------------------------------
# Key-builder tests (pure, no I/O)
# ---------------------------------------------------------------------------


class TestKeyBuilders:
    """Verify cache key format and tenant namespacing."""

    def test_business_config_key_contains_namespace(self):
        tid = uuid.uuid4()
        key = business_config_key(tid)
        assert NAMESPACE_BUSINESS_CONFIG in key
        assert str(tid) in key

    def test_whatsapp_phone_key_contains_namespace(self):
        phone = "+15551234567"
        key = whatsapp_phone_tenant_key(phone)
        assert NAMESPACE_WHATSAPP_PHONE_TENANT in key
        assert phone in key

    def test_different_tenants_produce_different_keys(self):
        tid1, tid2 = uuid.uuid4(), uuid.uuid4()
        assert business_config_key(tid1) != business_config_key(tid2)

    def test_build_key_without_identifier(self):
        key = _build_key("ns", "tenant-abc")
        assert key == "ns:tenant-abc"

    def test_build_key_with_identifier(self):
        key = _build_key("ns", "tenant-abc", "extra")
        assert key == "ns:tenant-abc:extra"


# ---------------------------------------------------------------------------
# Low-level cache helpers
# ---------------------------------------------------------------------------


class TestCacheHelpers:
    """Unit tests for cache_set, cache_get, cache_delete."""

    @pytest.mark.asyncio
    async def test_cache_set_serializes_to_json(self):
        mock_redis = make_mock_redis()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await cache_set("key:1", {"foo": "bar"}, ttl=60)

        assert result is True
        call_args = mock_redis.set.call_args
        stored_value = call_args[0][1]  # second positional arg is the value
        assert json.loads(stored_value) == {"foo": "bar"}
        assert call_args[1]["ex"] == 60

    @pytest.mark.asyncio
    async def test_cache_get_returns_deserialized_value_on_hit(self):
        payload = json.dumps({"id": "abc", "name": "Acme"})
        mock_redis = make_mock_redis(get_return=payload)
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await cache_get("key:1")

        assert result == {"id": "abc", "name": "Acme"}

    @pytest.mark.asyncio
    async def test_cache_get_returns_none_on_miss(self):
        mock_redis = make_mock_redis(get_return=None)
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await cache_get("key:missing")

        assert result is None

    @pytest.mark.asyncio
    async def test_cache_delete_returns_true_when_key_existed(self):
        mock_redis = make_mock_redis(delete_return=1)
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await cache_delete("key:1")

        assert result is True
        mock_redis.delete.assert_awaited_once_with("key:1")

    @pytest.mark.asyncio
    async def test_cache_delete_returns_false_when_key_missing(self):
        mock_redis = make_mock_redis(delete_return=0)
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await cache_delete("key:ghost")

        assert result is False

    @pytest.mark.asyncio
    async def test_cache_set_returns_false_on_redis_error(self):
        mock_redis = make_mock_redis(set_ok=False)
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await cache_set("key:1", {"x": 1}, ttl=30)

        assert result is False

    @pytest.mark.asyncio
    async def test_cache_get_returns_none_on_redis_error(self):
        mock_redis = AsyncMock()
        mock_redis.get = AsyncMock(side_effect=Exception("connection refused"))
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await cache_get("key:1")

        assert result is None

    @pytest.mark.asyncio
    async def test_graceful_degradation_when_redis_unavailable(self):
        """All helpers return safe defaults when get_redis_client returns None."""
        with patch("app.core.cache.get_redis_client", return_value=None):
            set_result = await cache_set("k", "v", ttl=10)
            get_result = await cache_get("k")
            del_result = await cache_delete("k")

        assert set_result is False
        assert get_result is None
        assert del_result is False


# ---------------------------------------------------------------------------
# CacheService — business configuration
# ---------------------------------------------------------------------------


class TestCacheServiceBusinessConfig:
    """Tests for the business configuration cache methods."""

    @pytest.mark.asyncio
    async def test_get_business_config_returns_cached_value(self):
        tid = uuid.uuid4()
        config = {"id": str(tid), "name": "Acme Corp", "greeting_message": "Hello!"}
        mock_redis = make_mock_redis(get_return=json.dumps(config))

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.get_business_config(tid)

        assert result == config
        expected_key = business_config_key(tid)
        mock_redis.get.assert_awaited_once_with(expected_key)

    @pytest.mark.asyncio
    async def test_get_business_config_returns_none_on_miss(self):
        tid = uuid.uuid4()
        mock_redis = make_mock_redis(get_return=None)

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.get_business_config(tid)

        assert result is None

    @pytest.mark.asyncio
    async def test_set_business_config_stores_with_correct_ttl(self):
        tid = uuid.uuid4()
        config = {"id": str(tid), "name": "Test Biz"}
        mock_redis = make_mock_redis()

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.set_business_config(tid, config)

        assert result is True
        call_args = mock_redis.set.call_args
        stored_key = call_args[0][0]
        assert stored_key == business_config_key(tid)
        # TTL comes from settings — verify a positive integer was passed
        assert call_args[1]["ex"] > 0

    @pytest.mark.asyncio
    async def test_invalidate_business_config_deletes_correct_key(self):
        tid = uuid.uuid4()
        mock_redis = make_mock_redis(delete_return=1)

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.invalidate_business_config(tid)

        assert result is True
        expected_key = business_config_key(tid)
        mock_redis.delete.assert_awaited_once_with(expected_key)

    @pytest.mark.asyncio
    async def test_tenant_isolation_different_tenants_use_different_keys(self):
        """Two tenants must never share the same cache key."""
        tid1, tid2 = uuid.uuid4(), uuid.uuid4()
        assert business_config_key(tid1) != business_config_key(tid2)

        config1 = {"name": "Acme"}
        config2 = {"name": "Globex"}

        # Simulate: tid1 is in cache, tid2 is not
        def fake_get(key: str) -> str | None:
            if key == business_config_key(tid1):
                return json.dumps(config1)
            return None

        mock_redis = make_mock_redis()
        mock_redis.get = AsyncMock(side_effect=fake_get)

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result1 = await svc.get_business_config(tid1)
            result2 = await svc.get_business_config(tid2)

        assert result1 == config1
        assert result2 is None  # should not bleed across tenants


# ---------------------------------------------------------------------------
# CacheService — WhatsApp phone → tenant_id mapping
# ---------------------------------------------------------------------------


class TestCacheServiceWhatsAppPhoneTenant:
    """Tests for the WhatsApp phone→tenant cache methods."""

    @pytest.mark.asyncio
    async def test_get_whatsapp_phone_tenant_returns_cached_value(self):
        phone = "+15551234567"
        tid = str(uuid.uuid4())
        mock_redis = make_mock_redis(get_return=json.dumps(tid))

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.get_whatsapp_phone_tenant(phone)

        assert result == tid
        mock_redis.get.assert_awaited_once_with(whatsapp_phone_tenant_key(phone))

    @pytest.mark.asyncio
    async def test_get_whatsapp_phone_tenant_returns_none_on_miss(self):
        phone = "+15550000000"
        mock_redis = make_mock_redis(get_return=None)

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.get_whatsapp_phone_tenant(phone)

        assert result is None

    @pytest.mark.asyncio
    async def test_set_whatsapp_phone_tenant_stores_tenant_id_as_string(self):
        phone = "+15551234567"
        tid = uuid.uuid4()
        mock_redis = make_mock_redis()

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.set_whatsapp_phone_tenant(phone, tid)

        assert result is True
        call_args = mock_redis.set.call_args
        stored_key = call_args[0][0]
        assert stored_key == whatsapp_phone_tenant_key(phone)
        # Value must be JSON-encoded string UUID
        stored_value = json.loads(call_args[0][1])
        assert stored_value == str(tid)

    @pytest.mark.asyncio
    async def test_invalidate_whatsapp_phone_tenant_deletes_correct_key(self):
        phone = "+15551234567"
        mock_redis = make_mock_redis(delete_return=1)

        svc = CacheService()
        with patch("app.core.cache.get_redis_client", return_value=mock_redis):
            result = await svc.invalidate_whatsapp_phone_tenant(phone)

        assert result is True
        expected_key = whatsapp_phone_tenant_key(phone)
        mock_redis.delete.assert_awaited_once_with(expected_key)


# ---------------------------------------------------------------------------
# BusinessService cache integration
# ---------------------------------------------------------------------------


class TestBusinessServiceCacheIntegration:
    """
    Tests for cache integration in BusinessService.

    Uses mocked DB session and cache to verify the read-through and
    invalidation logic without requiring a real database or Redis.
    """

    def _make_business(self, business_id: uuid.UUID, name: str = "Test Biz") -> MagicMock:
        """Helper to create a mock Business ORM instance."""
        biz = MagicMock()
        biz.id = business_id
        biz.name = name
        biz.whatsapp_phone_number = "+15551234567"
        biz.whatsapp_business_account_id = None
        biz.whatsapp_access_token = None
        biz.calendar_provider = None
        biz.calendar_access_token = None
        biz.calendar_refresh_token = None
        biz.calendar_token_expiry = None
        biz.business_hours = {}
        biz.ai_configuration = {}
        biz.greeting_message = "Hello!"
        biz.created_at = None
        biz.updated_at = None
        return biz

    @pytest.mark.asyncio
    async def test_get_business_by_id_returns_from_cache_on_hit(self):
        """Cache hit: no DB query should be issued."""
        from app.services.business_service import BusinessService

        tid = uuid.uuid4()
        cached_data = {
            "id": str(tid),
            "name": "Cached Biz",
            "whatsapp_phone_number": None,
            "whatsapp_business_account_id": None,
            "whatsapp_access_token": None,
            "calendar_provider": None,
            "calendar_access_token": None,
            "calendar_refresh_token": None,
            "calendar_token_expiry": None,
            "business_hours": {},
            "ai_configuration": {},
            "greeting_message": "Hi",
            "created_at": None,
            "updated_at": None,
        }

        mock_db = AsyncMock()
        svc = BusinessService(db=mock_db)

        with patch(
            "app.services.business_service.cache_service.get_business_config",
            new=AsyncMock(return_value=cached_data),
        ):
            result = await svc.get_business_by_id(tid)

        # DB should not have been queried
        mock_db.execute.assert_not_called()
        assert result.name == "Cached Biz"

    @pytest.mark.asyncio
    async def test_get_business_by_id_queries_db_on_cache_miss(self):
        """Cache miss: DB is queried and cache is warmed."""
        from app.services.business_service import BusinessService

        tid = uuid.uuid4()
        biz = self._make_business(tid)

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = biz
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)

        svc = BusinessService(db=mock_db)

        set_calls = []

        async def fake_set(tenant_id, config):
            set_calls.append((tenant_id, config))
            return True

        with (
            patch(
                "app.services.business_service.cache_service.get_business_config",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.business_service.cache_service.set_business_config",
                new=fake_set,
            ),
        ):
            result = await svc.get_business_by_id(tid)

        mock_db.execute.assert_called_once()
        assert result is biz
        assert len(set_calls) == 1
        assert set_calls[0][0] == tid

    @pytest.mark.asyncio
    async def test_update_profile_invalidates_cache(self):
        """After a profile update the cache entry for the tenant must be deleted."""
        from app.services.business_service import BusinessService

        tid = uuid.uuid4()
        biz = self._make_business(tid)

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = biz
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()

        svc = BusinessService(db=mock_db)

        invalidate_calls = []

        async def fake_invalidate(tenant_id):
            invalidate_calls.append(tenant_id)
            return True

        with patch(
            "app.services.business_service.cache_service.invalidate_business_config",
            new=fake_invalidate,
        ):
            await svc.update_business_profile(tid, name="New Name")

        assert tid in invalidate_calls

    @pytest.mark.asyncio
    async def test_update_whatsapp_credentials_invalidates_cache(self):
        """Updating WhatsApp credentials invalidates the business config cache."""
        from app.services.business_service import BusinessService

        tid = uuid.uuid4()
        biz = self._make_business(tid)
        biz.whatsapp_phone_number = "+15550000000"

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = biz
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()

        svc = BusinessService(db=mock_db)

        config_invalidate_calls = []
        phone_invalidate_calls = []

        async def fake_invalidate_config(tenant_id):
            config_invalidate_calls.append(tenant_id)
            return True

        async def fake_invalidate_phone(phone):
            phone_invalidate_calls.append(phone)
            return True

        with (
            patch(
                "app.services.business_service.cache_service.invalidate_business_config",
                new=fake_invalidate_config,
            ),
            patch(
                "app.services.business_service.cache_service.invalidate_whatsapp_phone_tenant",
                new=fake_invalidate_phone,
            ),
        ):
            # Change the phone number — should invalidate both config and old-phone mapping
            await svc.update_whatsapp_credentials(
                tid, phone_number="+15559999999"
            )

        assert tid in config_invalidate_calls
        # Old phone must be evicted from the phone→tenant cache
        assert "+15550000000" in phone_invalidate_calls


# ---------------------------------------------------------------------------
# WhatsApp webhook handler cache integration
# ---------------------------------------------------------------------------


class TestWebhookHandlerCacheIntegration:
    """Tests for the phone→tenant cache path in the webhook handler."""

    @pytest.mark.asyncio
    async def test_get_tenant_id_returns_from_cache_on_hit(self):
        """Cache hit: DB is not queried."""
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        tid = uuid.uuid4()
        phone = "+15551234567"

        mock_db = AsyncMock()
        handler = WhatsAppWebhookHandler(db=mock_db)

        with patch(
            "app.services.whatsapp.webhook_handler.cache_service.get_whatsapp_phone_tenant",
            new=AsyncMock(return_value=str(tid)),
        ):
            result = await handler.get_tenant_id_by_business_phone(phone)

        mock_db.execute.assert_not_called()
        assert result == tid

    @pytest.mark.asyncio
    async def test_get_tenant_id_queries_db_on_cache_miss(self):
        """Cache miss: DB is queried and cache is warmed."""
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        tid = uuid.uuid4()
        phone = "+15551234567"

        biz = MagicMock()
        biz.id = tid

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = biz
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)

        handler = WhatsAppWebhookHandler(db=mock_db)

        set_calls = []

        async def fake_set(phone_number, tenant_id):
            set_calls.append((phone_number, tenant_id))
            return True

        with (
            patch(
                "app.services.whatsapp.webhook_handler.cache_service.get_whatsapp_phone_tenant",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.whatsapp.webhook_handler.cache_service.set_whatsapp_phone_tenant",
                new=fake_set,
            ),
        ):
            result = await handler.get_tenant_id_by_business_phone(phone)

        mock_db.execute.assert_called_once()
        assert result == tid
        assert len(set_calls) == 1
        assert set_calls[0][0] == phone
        assert set_calls[0][1] == tid

    @pytest.mark.asyncio
    async def test_get_tenant_id_returns_none_for_unknown_phone(self):
        """No business matching the phone: returns None without warming cache."""
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        phone = "+15550000000"

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)

        handler = WhatsAppWebhookHandler(db=mock_db)

        set_calls = []

        async def fake_set(phone_number, tenant_id):
            set_calls.append((phone_number, tenant_id))
            return True

        with (
            patch(
                "app.services.whatsapp.webhook_handler.cache_service.get_whatsapp_phone_tenant",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.whatsapp.webhook_handler.cache_service.set_whatsapp_phone_tenant",
                new=fake_set,
            ),
        ):
            result = await handler.get_tenant_id_by_business_phone(phone)

        assert result is None
        # Cache must not be warmed with a None mapping
        assert len(set_calls) == 0
