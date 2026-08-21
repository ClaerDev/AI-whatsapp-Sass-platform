"""Pytest configuration and fixtures for integration tests."""
import os
import sys
import types
import asyncio
from typing import AsyncGenerator
import uuid

# ── Stub out app.db.session before any app imports ──────────────────────────
# ``app/db/session.py`` calls ``create_async_engine`` at module level with
# arguments that are invalid when NullPool is selected (pool_size /
# max_overflow).  Unit tests never need a real DB; integration tests that DO
# need one override the fixture anyway.  Installing this stub prevents the
# import-time TypeError so that ``pytest`` can at least collect all tests.
_db_stub = types.ModuleType("app.db.session")
from unittest.mock import AsyncMock as _AsyncMock, MagicMock as _MagicMock
_db_stub.engine = _MagicMock()
_db_stub.AsyncSessionLocal = _MagicMock()
_db_stub.get_db = _AsyncMock()
_db_stub.init_db = _AsyncMock()
_db_stub.close_db = _AsyncMock()
if "app.db.session" not in sys.modules:
    sys.modules["app.db.session"] = _db_stub
# ────────────────────────────────────────────────────────────────────────────

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy import text
from httpx import AsyncClient, ASGITransport

try:
    from app.main import app
except Exception:  # pragma: no cover — integration env without real DB
    app = None  # type: ignore[assignment]
try:
    from app.core.deps import get_db
except Exception:
    get_db = None  # type: ignore[assignment]
from app.core.security import get_password_hash
from app.models.user import User
from app.models.business import Business


@pytest.fixture(scope="session")
def event_loop():
    """Create an event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def database_url() -> str:
    """Get database URL from environment or use default test database."""
    return os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist"
    )


@pytest_asyncio.fixture(scope="session")
async def db_engine(database_url: str):
    """Create async database engine for testing."""
    engine = create_async_engine(
        database_url,
        echo=False,
        pool_pre_ping=True,
    )
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    """Create a new database session for a test with transaction rollback."""
    async_session = async_sessionmaker(
        db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    
    async with async_session() as session:
        async with session.begin():
            yield session
            # Rollback after each test to keep database clean
            await session.rollback()


@pytest_asyncio.fixture
async def db(db_session: AsyncSession) -> AsyncSession:
    """Alias for db_session for convenience."""
    return db_session


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Create async HTTP client for testing API endpoints."""
    
    # Override get_db dependency to use test database session
    async def override_get_db():
        yield db_session
    
    app.dependency_overrides[get_db] = override_get_db
    
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
    
    # Clean up
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def test_user_and_business(db_session: AsyncSession):
    """
    Create a test business and user for authentication tests.
    
    Returns:
        Tuple of (User, Business, plain_password)
    """
    # Create test business
    business = Business(
        name="Test Business",
        ai_configuration={"temperature": 0.7, "max_tokens": 1000},
    )
    db_session.add(business)
    await db_session.flush()
    
    # Create test user
    plain_password = "TestPassword123"
    user = User(
        email="testuser@example.com",
        hashed_password=get_password_hash(plain_password),
        full_name="Test User",
        role="business_owner",
        is_active=True,
        tenant_id=business.id,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    await db_session.refresh(business)
    
    return user, business, plain_password



@pytest_asyncio.fixture
async def authenticated_client(client: AsyncClient, test_user_and_business) -> AsyncClient:
    """
    Create an authenticated HTTP client with JWT token.
    
    Returns AsyncClient with Authorization header set for the test user.
    """
    user, business, plain_password = test_user_and_business
    
    # Login to get JWT token
    login_data = {
        "email": user.email,
        "password": plain_password,
    }
    response = await client.post("/api/v1/auth/login", json=login_data)
    token = response.json()["access_token"]
    
    # Set authorization header
    client.headers["Authorization"] = f"Bearer {token}"
    
    return client


@pytest_asyncio.fixture
async def auth_headers(test_user_and_business, client: AsyncClient) -> dict:
    """
    Create authentication headers with JWT token.
    
    Returns dict with Authorization header for the test user.
    """
    user, business, plain_password = test_user_and_business
    
    # Login to get JWT token
    login_data = {
        "email": user.email,
        "password": plain_password,
    }
    response = await client.post("/api/v1/auth/login", json=login_data)
    token = response.json()["access_token"]
    
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def test_db(db_session: AsyncSession) -> AsyncSession:
    """Alias for db_session with clearer name."""
    return db_session


@pytest_asyncio.fixture
async def test_tenant_id(test_user_and_business) -> uuid.UUID:
    """Get the tenant ID from test user and business."""
    user, business, plain_password = test_user_and_business
    return business.id


@pytest_asyncio.fixture
async def test_business(db_session: AsyncSession) -> Business:
    """
    Create a test business for non-authenticated tests.
    
    Returns:
        Business instance
    """
    business = Business(
        name="Test Business",
        ai_configuration={"temperature": 0.7, "max_tokens": 1000},
    )
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    
    return business
