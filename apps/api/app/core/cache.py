"""
Redis cache client and service for the AI Receptionist Platform.

Provides an async Redis-backed cache with:
- Tenant-namespaced keys for full multi-tenancy isolation (Requirement 1.x)
- Configurable TTLs for each cached data category (Requirement 15.3)
- Cache invalidation helpers for mutation paths
- Graceful degradation when Redis is unavailable

All cache keys are prefixed with a namespace and the tenant_id so that
different businesses can never observe each other's cached data.

Requirements: 15.3
"""

import json
import logging
from typing import Any, Optional
from uuid import UUID

import redis.asyncio as aioredis

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Key namespace constants
# ---------------------------------------------------------------------------

NAMESPACE_BUSINESS_CONFIG = "business_config"
NAMESPACE_WHATSAPP_PHONE_TENANT = "wa_phone_tenant"


# ---------------------------------------------------------------------------
# Low-level Redis client management
# ---------------------------------------------------------------------------

_redis_client: Optional[aioredis.Redis] = None


async def get_redis_client() -> Optional[aioredis.Redis]:
    """
    Return (or lazily create) the shared async Redis client.

    Returns None instead of raising if Redis is unavailable so callers can
    degrade gracefully without taking down the API.
    """
    global _redis_client

    if _redis_client is not None:
        return _redis_client

    try:
        client = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        # Ping to verify the connection is live before caching it.
        await client.ping()
        _redis_client = client
        logger.info("Redis cache client connected to %s", settings.REDIS_URL)
    except Exception as exc:
        logger.warning(
            "Redis unavailable — cache disabled (degraded mode): %s", exc
        )
        return None

    return _redis_client


async def close_redis_client() -> None:
    """Close the shared Redis client during application shutdown."""
    global _redis_client
    if _redis_client is not None:
        try:
            await _redis_client.aclose()
            logger.info("Redis cache client closed")
        except Exception as exc:
            logger.warning("Error closing Redis cache client: %s", exc)
        finally:
            _redis_client = None


# ---------------------------------------------------------------------------
# Key builders (tenant-namespaced)
# ---------------------------------------------------------------------------

def _build_key(namespace: str, tenant_id: str | UUID, identifier: str = "") -> str:
    """
    Build a cache key in the form ``{namespace}:{tenant_id}[:{identifier}]``.

    Namespacing by tenant_id ensures that cached data for one business is
    completely isolated from every other business (Requirement 1.x).
    """
    base = f"{namespace}:{tenant_id}"
    return f"{base}:{identifier}" if identifier else base


def business_config_key(tenant_id: str | UUID) -> str:
    """Cache key for the business configuration object."""
    return _build_key(NAMESPACE_BUSINESS_CONFIG, tenant_id)


def whatsapp_phone_tenant_key(phone_number: str) -> str:
    """
    Cache key for the WhatsApp phone → tenant_id mapping.

    This mapping is not tenant-specific itself, but it is keyed on the phone
    number so lookups stay O(1) without a full-scan.
    """
    return f"{NAMESPACE_WHATSAPP_PHONE_TENANT}:{phone_number}"


# ---------------------------------------------------------------------------
# Generic cache helpers
# ---------------------------------------------------------------------------

async def cache_set(key: str, value: Any, ttl: int) -> bool:
    """
    Serialize ``value`` to JSON and store it in Redis with the given TTL.

    Returns True on success, False on any error (Redis down, serialization
    failure, etc.).  Callers should not branch on the return value for
    correctness — the cache is a performance optimisation, not a primary
    store.
    """
    client = await get_redis_client()
    if client is None:
        return False

    try:
        serialized = json.dumps(value, default=str)
        await client.set(key, serialized, ex=ttl)
        logger.debug("Cache SET %s (ttl=%ds)", key, ttl)
        return True
    except Exception as exc:
        logger.warning("Cache SET failed for key %s: %s", key, exc)
        return False


async def cache_get(key: str) -> Optional[Any]:
    """
    Retrieve and deserialize a value from Redis.

    Returns None on a cache miss or any error.
    """
    client = await get_redis_client()
    if client is None:
        return None

    try:
        raw = await client.get(key)
        if raw is None:
            logger.debug("Cache MISS %s", key)
            return None

        logger.debug("Cache HIT %s", key)
        return json.loads(raw)
    except Exception as exc:
        logger.warning("Cache GET failed for key %s: %s", key, exc)
        return None


async def cache_delete(key: str) -> bool:
    """
    Delete a single cache entry.

    Returns True if the key existed and was deleted, False otherwise.
    """
    client = await get_redis_client()
    if client is None:
        return False

    try:
        deleted = await client.delete(key)
        logger.debug("Cache DELETE %s (existed=%s)", key, bool(deleted))
        return bool(deleted)
    except Exception as exc:
        logger.warning("Cache DELETE failed for key %s: %s", key, exc)
        return False


async def cache_delete_pattern(pattern: str) -> int:
    """
    Delete all keys matching a Redis glob ``pattern`` using SCAN + DEL.

    Returns the number of keys deleted.  Uses SCAN rather than KEYS to avoid
    blocking the Redis event loop on large key spaces.
    """
    client = await get_redis_client()
    if client is None:
        return 0

    deleted = 0
    try:
        async for key in client.scan_iter(match=pattern):
            await client.delete(key)
            deleted += 1
        if deleted:
            logger.debug("Cache DELETE pattern=%s deleted=%d keys", pattern, deleted)
    except Exception as exc:
        logger.warning(
            "Cache DELETE pattern=%s failed: %s", pattern, exc
        )

    return deleted


# ---------------------------------------------------------------------------
# Domain-specific cache operations
# ---------------------------------------------------------------------------

class CacheService:
    """
    High-level cache service with domain-specific methods.

    Wraps the low-level helpers and encodes the TTL policy and serialization
    format for each cached entity type.

    Requirements: 15.3
    """

    # ---- Business configuration ----------------------------------------

    async def get_business_config(
        self, tenant_id: str | UUID
    ) -> Optional[dict]:
        """
        Return cached business configuration for *tenant_id*, or None on miss.

        The caller is responsible for falling back to the database and calling
        ``set_business_config`` to warm the cache.
        """
        key = business_config_key(tenant_id)
        return await cache_get(key)

    async def set_business_config(
        self, tenant_id: str | UUID, config: dict
    ) -> bool:
        """
        Store business configuration in the cache.

        TTL is controlled by ``settings.CACHE_BUSINESS_CONFIG_TTL``.
        """
        key = business_config_key(tenant_id)
        return await cache_set(key, config, ttl=settings.CACHE_BUSINESS_CONFIG_TTL)

    async def invalidate_business_config(self, tenant_id: str | UUID) -> bool:
        """
        Remove business configuration from the cache.

        Must be called whenever business settings are updated so stale data
        is never served.
        """
        key = business_config_key(tenant_id)
        return await cache_delete(key)

    # ---- WhatsApp phone → tenant_id mapping ----------------------------

    async def get_whatsapp_phone_tenant(
        self, phone_number: str
    ) -> Optional[str]:
        """
        Return cached tenant_id UUID string for *phone_number*, or None.
        """
        key = whatsapp_phone_tenant_key(phone_number)
        return await cache_get(key)

    async def set_whatsapp_phone_tenant(
        self, phone_number: str, tenant_id: str | UUID
    ) -> bool:
        """
        Cache the WhatsApp phone → tenant_id mapping.

        TTL is controlled by ``settings.CACHE_WHATSAPP_PHONE_TENANT_TTL``.
        The value is stored as a string UUID.
        """
        key = whatsapp_phone_tenant_key(phone_number)
        return await cache_set(
            key,
            str(tenant_id),
            ttl=settings.CACHE_WHATSAPP_PHONE_TENANT_TTL,
        )

    async def invalidate_whatsapp_phone_tenant(self, phone_number: str) -> bool:
        """
        Remove a WhatsApp phone → tenant_id mapping from the cache.

        Call this when a business updates or removes their WhatsApp number.
        """
        key = whatsapp_phone_tenant_key(phone_number)
        return await cache_delete(key)


# Module-level singleton — import and use directly in services.
cache_service = CacheService()
