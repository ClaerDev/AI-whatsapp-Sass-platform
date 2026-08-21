"""
E2E test configuration.

These tests exercise the full HTTP layer of the FastAPI application without
a real database or external services.  All I/O is replaced with mocks so
the tests are fast, deterministic, and runnable without infrastructure.

Strategy
--------
- ``get_db`` is overridden via ``app.dependency_overrides`` to yield a mocked
  AsyncSession that records every SQLAlchemy call.
- Each test that needs a "logged-in" user injects a valid JWT directly rather
  than round-tripping through the auth endpoint (which would hit the mocked DB
  and could be flakey).  The ``auth_token`` / ``auth_headers`` fixtures produce
  a real JWT signed with the test SECRET_KEY.
- External service calls (WhatsApp, Google Calendar, OpenAI, Redis) are patched
  at the source module level so they never make real network calls.
"""

import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Ensure test environment variables are set before any app imports
os.environ.setdefault("SECRET_KEY", "e2e-test-secret-key-0000000000000000000000000000000000000000000000")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test_db")
os.environ.setdefault("WHATSAPP_APP_SECRET", "e2e-test-whatsapp-secret")
os.environ.setdefault("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "e2e-verify-token")
os.environ.setdefault("OPENAI_API_KEY", "sk-test-key")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("ENCRYPTION_KEY", "e2e-test-encrypt-key-0000000000000000")

from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.core.deps import get_db


# ---------------------------------------------------------------------------
# Shared test data factories
# ---------------------------------------------------------------------------

def make_tenant_id() -> uuid.UUID:
    return uuid.uuid4()


def make_user_id() -> uuid.UUID:
    return uuid.uuid4()


def build_access_token(
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    email: str = "owner@testbiz.com",
    role: str = "business_owner",
) -> str:
    """Create a signed JWT for tests — no DB call needed."""
    return create_access_token(
        user_id=str(user_id),
        tenant_id=str(tenant_id),
        email=email,
        role=role,
    )


def build_auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Mock DB session fixture
# ---------------------------------------------------------------------------

def make_mock_db():
    """Return a fresh AsyncMock that pretends to be an AsyncSession."""
    session = AsyncMock()
    session.execute = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    session.get = AsyncMock(return_value=None)
    return session


@pytest_asyncio.fixture
async def mock_db():
    """Provide a mock AsyncSession and wire it into FastAPI's dependency system."""
    session = make_mock_db()

    async def _override_get_db() -> AsyncGenerator:
        yield session

    app.dependency_overrides[get_db] = _override_get_db
    yield session
    app.dependency_overrides.pop(get_db, None)


# ---------------------------------------------------------------------------
# HTTP client fixture
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def client(mock_db) -> AsyncGenerator[AsyncClient, None]:
    """AsyncClient bound to the ASGI app — no real server needed."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as ac:
        yield ac


# ---------------------------------------------------------------------------
# Auth helpers shared across tests
# ---------------------------------------------------------------------------

@pytest.fixture
def tenant_id() -> uuid.UUID:
    return make_tenant_id()


@pytest.fixture
def user_id() -> uuid.UUID:
    return make_user_id()


@pytest.fixture
def auth_token(tenant_id, user_id) -> str:
    return build_access_token(user_id=user_id, tenant_id=tenant_id)


@pytest.fixture
def auth_headers(auth_token) -> dict:
    return build_auth_headers(auth_token)


# ---------------------------------------------------------------------------
# WhatsApp signature helper
# ---------------------------------------------------------------------------

def make_whatsapp_signature(payload: bytes, secret: str = "e2e-test-whatsapp-secret") -> str:
    """Compute the X-Hub-Signature-256 header value for a webhook payload."""
    digest = hmac.new(
        key=secret.encode(),
        msg=payload,
        digestmod=hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"
