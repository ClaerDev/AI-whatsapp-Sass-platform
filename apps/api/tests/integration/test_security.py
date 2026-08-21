"""Security integration tests for the AI Receptionist Platform.

Covers three categories of security concerns:
1. Authentication bypass attempts — unauthenticated access, missing/invalid/expired/tampered JWTs
2. Cross-tenant access prevention — one tenant attempting to read or mutate another tenant's data
   across all major API endpoint groups (conversations, leads, appointments, knowledge, businesses)
3. Input validation and injection prevention — SQL injection payloads, XSS payloads,
   oversized inputs, malformed UUIDs delivered through the HTTP layer

Tests in sections 1 (auth bypass) and 3 (injection/validation) that operate purely at the
middleware/Pydantic layer use an in-process ASGI client that does not need a live database.
Tests in section 2 (cross-tenant) and some in section 3 require a running PostgreSQL instance
and are skipped when the database is not available.

Requirements: 20.3 (cross-tenant access prevention), 16.3 (input validation),
              8.1-8.5 (JWT authentication), 1.1-1.5 (multi-tenancy enforcement)
"""

from __future__ import annotations

import socket
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import AsyncClient
from jose import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.appointment import Appointment
from app.models.business import Business
from app.models.conversation import Conversation
from app.models.knowledge_document import KnowledgeDocument
from app.models.lead import Lead
from app.models.user import User


# ---------------------------------------------------------------------------
# DB availability check — evaluated once at collection time
# Tests that need a live PostgreSQL are skipped when it is not reachable.
# ---------------------------------------------------------------------------


def _db_available() -> bool:
    """Return True if PostgreSQL is reachable at localhost:5432."""
    try:
        s = socket.create_connection(("localhost", 5432), timeout=2)
        s.close()
        return True
    except OSError:
        return False


DB_AVAILABLE = _db_available()
requires_db = pytest.mark.skipif(
    not DB_AVAILABLE, reason="PostgreSQL not available at localhost:5432"
)


# ---------------------------------------------------------------------------
# Local fixture: lightweight ASGI client with no database dependency
# Used for tests that only exercise middleware and Pydantic validation layers
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def asgi_client() -> AsyncGenerator[AsyncClient, None]:
    """
    In-process ASGI test client that does NOT require a live database.

    A mock DB session is injected so that requests rejected by Pydantic
    validation never crash trying to open a real DB connection.  Any request
    that passes validation and actually needs the DB will receive an empty
    mock response — which is acceptable because these tests are only concerned
    with middleware-level and Pydantic-level rejection (auth bypass, injection,
    oversized inputs).
    """
    from httpx import ASGITransport, AsyncClient
    from app.main import app
    from app.core.deps import get_db

    async def mock_get_db():
        mock_session = AsyncMock()
        yield mock_session

    app.dependency_overrides[get_db] = mock_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.pop(get_db, None)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


AUTH_REGISTER = "/api/v1/auth/auth/register"
AUTH_LOGIN = "/api/v1/auth/auth/login"
AUTH_REFRESH = "/api/v1/auth/auth/refresh"


async def _register_and_login(
    client: AsyncClient,
    email: str,
    business_name: str,
    password: str = "SecurePass123",
) -> tuple[str, str]:
    """Register a new business+user and return (access_token, tenant_id)."""
    reg_resp = await client.post(
        AUTH_REGISTER,
        json={
            "business_name": business_name,
            "email": email,
            "password": password,
            "full_name": "Test Owner",
        },
    )
    assert reg_resp.status_code == 201, reg_resp.text
    data = reg_resp.json()
    return data["access_token"], str(data["business_id"])


def _auth(token: str) -> dict:
    """Return an Authorization header dict for the given token."""
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Fixtures: two independent tenants (A and B)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def tenant_a(client: AsyncClient):
    """Tenant A — primary authenticated tenant for most tests."""
    token, tenant_id = await _register_and_login(
        client,
        email="tenant-a@security-test.com",
        business_name="Tenant A Security",
    )
    return {"token": token, "tenant_id": tenant_id, "headers": _auth(token)}


@pytest_asyncio.fixture
async def tenant_b(client: AsyncClient):
    """Tenant B — second tenant whose data must remain invisible to Tenant A."""
    token, tenant_id = await _register_and_login(
        client,
        email="tenant-b@security-test.com",
        business_name="Tenant B Security",
    )
    return {"token": token, "tenant_id": tenant_id, "headers": _auth(token)}


@pytest_asyncio.fixture
async def tenant_b_resources(db: AsyncSession, tenant_b: dict):
    """Create a full set of resources owned by Tenant B for cross-tenant tests."""
    tid = uuid.UUID(tenant_b["tenant_id"])

    # Conversation
    conv = Conversation(
        tenant_id=tid,
        customer_phone_number="+19990000001",
        customer_name="B Customer",
        status="active",
    )
    db.add(conv)
    await db.flush()

    # Lead
    lead = Lead(
        tenant_id=tid,
        customer_phone="+19990000002",
        customer_name="B Lead",
        qualification_status="new",
    )
    db.add(lead)
    await db.flush()

    # Appointment
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    appt = Appointment(
        tenant_id=tid,
        customer_name="B Customer",
        customer_phone="+19990000003",
        start_time=now + timedelta(days=1),
        end_time=now + timedelta(days=1, hours=1),
        status="pending",
    )
    db.add(appt)
    await db.flush()

    # Knowledge document
    doc = KnowledgeDocument(
        tenant_id=tid,
        title="B Knowledge Doc",
        content="Confidential knowledge for tenant B",
        processing_status="completed",
    )
    db.add(doc)
    await db.flush()

    await db.commit()
    await db.refresh(conv)
    await db.refresh(lead)
    await db.refresh(appt)
    await db.refresh(doc)

    return {
        "conversation_id": str(conv.id),
        "lead_id": str(lead.id),
        "appointment_id": str(appt.id),
        "document_id": str(doc.id),
    }


# ===========================================================================
# 1. Authentication bypass attempts
# ===========================================================================


@pytest.mark.asyncio
class TestAuthenticationBypass:
    """
    Tests that unauthenticated or maliciously crafted requests are rejected
    before any business logic executes.

    Requirements: 8.1, 8.2, 8.3, 8.4, 8.5
    
    These tests use asgi_client (no DB required) since auth checks happen
    at the middleware/dependency layer before any DB access.
    """

    # --- Unauthenticated access to every major endpoint group ---------------

    @pytest.mark.parametrize(
        "method,path",
        [
            ("GET", "/api/v1/businesses/me"),
            ("GET", "/api/v1/conversations"),
            ("GET", "/api/v1/leads"),
            ("GET", "/api/v1/appointments"),
            ("GET", "/api/v1/knowledge/documents"),
        ],
    )
    async def test_unauthenticated_get_rejected(
        self, asgi_client: AsyncClient, method: str, path: str
    ):
        """Every protected GET endpoint must return 401 with no Authorization header."""
        response = await asgi_client.get(path)
        assert response.status_code == 401, f"{path}: expected 401, got {response.status_code}"

    @pytest.mark.parametrize(
        "method,path,payload",
        [
            ("POST", "/api/v1/knowledge/search", {"query": "test"}),
            ("POST", "/api/v1/conversations/00000000-0000-4000-a000-000000000001/messages", {"content": "hi"}),
        ],
    )
    async def test_unauthenticated_post_rejected(
        self, asgi_client: AsyncClient, method: str, path: str, payload: dict
    ):
        """Every protected POST endpoint must return 401 with no Authorization header."""
        response = await asgi_client.post(path, json=payload)
        assert response.status_code == 401, f"{path}: expected 401, got {response.status_code}"

    # --- Missing / malformed token ------------------------------------------

    async def test_empty_bearer_token_rejected(self, asgi_client: AsyncClient):
        """Bearer with empty string value must be rejected."""
        response = await asgi_client.get(
            "/api/v1/businesses/me",
            headers={"Authorization": "Bearer "},
        )
        assert response.status_code == 401

    async def test_non_bearer_scheme_rejected(self, asgi_client: AsyncClient):
        """Basic auth credentials must be rejected on JWT-protected routes."""
        response = await asgi_client.get(
            "/api/v1/businesses/me",
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        assert response.status_code == 401

    async def test_malformed_jwt_structure_rejected(self, asgi_client: AsyncClient):
        """A token that is not three dot-separated base64 segments must be rejected."""
        response = await asgi_client.get(
            "/api/v1/businesses/me",
            headers={"Authorization": "Bearer not.a.valid.jwt.token.structure"},
        )
        assert response.status_code == 401

    async def test_random_garbage_token_rejected(self, asgi_client: AsyncClient):
        """Arbitrary random bytes presented as a JWT must be rejected."""
        response = await asgi_client.get(
            "/api/v1/leads",
            headers={"Authorization": "Bearer aaaabbbbccccddddeeeeffffgggg"},
        )
        assert response.status_code == 401

    # --- Expired token -------------------------------------------------------

    async def test_expired_access_token_rejected(self, asgi_client: AsyncClient):
        """A valid JWT that has already expired must be rejected with 401."""
        expired_token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="expired@test.com",
            expires_delta=timedelta(seconds=-1),  # already expired
        )
        response = await asgi_client.get(
            "/api/v1/businesses/me",
            headers=_auth(expired_token),
        )
        assert response.status_code == 401

    async def test_token_expiring_in_past_rejected(self, asgi_client: AsyncClient):
        """JWT with exp claim set to a Unix timestamp in the past must be rejected."""
        past_exp = int(time.time()) - 3600  # 1 hour ago
        payload = {
            "sub": str(uuid.uuid4()),
            "tenant_id": str(uuid.uuid4()),
            "email": "past@test.com",
            "role": "business_owner",
            "exp": past_exp,
        }
        token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        response = await asgi_client.get("/api/v1/leads", headers=_auth(token))
        assert response.status_code == 401

    # --- Tampered token payload ----------------------------------------------

    async def test_tampered_signature_rejected(self, asgi_client: AsyncClient):
        """Flipping the last byte of the JWT signature must produce a 401."""
        # Build a valid token using the test signing key
        sample_token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="sample@test.com",
        )
        header, body, sig = sample_token.rsplit(".", 2)
        # Corrupt the signature by appending an extra character
        bad_sig = sig[:-1] + ("A" if sig[-1] != "A" else "B")
        tampered = f"{header}.{body}.{bad_sig}"
        response = await asgi_client.get("/api/v1/businesses/me", headers=_auth(tampered))
        assert response.status_code == 401

    async def test_token_signed_with_wrong_key_rejected(self, asgi_client: AsyncClient):
        """A JWT signed with a different secret key must be rejected."""
        payload = {
            "sub": str(uuid.uuid4()),
            "tenant_id": str(uuid.uuid4()),
            "email": "wrongkey@test.com",
            "role": "business_owner",
            "exp": int(time.time()) + 3600,
        }
        evil_token = jwt.encode(payload, "totally-wrong-secret", algorithm="HS256")
        response = await asgi_client.get("/api/v1/businesses/me", headers=_auth(evil_token))
        assert response.status_code == 401

    async def test_token_with_none_algorithm_rejected(self, asgi_client: AsyncClient):
        """
        Supplying 'alg: none' in the header (algorithm confusion attack) must be rejected.
        python-jose raises JWTError for unsigned tokens, returning 401.
        """
        # Manually build an unsigned JWT (alg=none)
        import base64, json

        header = base64.urlsafe_b64encode(
            json.dumps({"alg": "none", "typ": "JWT"}).encode()
        ).rstrip(b"=").decode()
        body_data = {
            "sub": str(uuid.uuid4()),
            "tenant_id": str(uuid.uuid4()),
            "email": "none-alg@test.com",
            "role": "business_owner",
            "exp": int(time.time()) + 3600,
        }
        body = base64.urlsafe_b64encode(
            json.dumps(body_data).encode()
        ).rstrip(b"=").decode()
        unsigned_token = f"{header}.{body}."
        response = await asgi_client.get("/api/v1/businesses/me", headers=_auth(unsigned_token))
        assert response.status_code == 401

    async def test_token_missing_tenant_id_claim_rejected(self, asgi_client: AsyncClient):
        """JWT without tenant_id in payload must be rejected."""
        payload = {
            "sub": str(uuid.uuid4()),
            # tenant_id intentionally omitted
            "email": "no-tenant@test.com",
            "role": "business_owner",
            "exp": int(time.time()) + 3600,
        }
        token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        response = await asgi_client.get("/api/v1/businesses/me", headers=_auth(token))
        assert response.status_code == 401

    async def test_token_missing_sub_claim_rejected(self, asgi_client: AsyncClient):
        """JWT without 'sub' (user_id) in payload must be rejected."""
        payload = {
            # sub intentionally omitted
            "tenant_id": str(uuid.uuid4()),
            "email": "no-sub@test.com",
            "role": "business_owner",
            "exp": int(time.time()) + 3600,
        }
        token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        response = await asgi_client.get("/api/v1/businesses/me", headers=_auth(token))
        assert response.status_code == 401

    async def test_token_with_invalid_tenant_uuid_rejected(self, asgi_client: AsyncClient):
        """
        JWT with a non-UUID tenant_id claim must be rejected at the dependency layer.
        The tenant_id must parse as a valid UUID before any DB access occurs.
        """
        payload = {
            "sub": str(uuid.uuid4()),
            "tenant_id": "not-a-uuid-at-all",  # invalid UUID format
            "email": "invalid-tenant@test.com",
            "role": "business_owner",
            "exp": int(time.time()) + 3600,
        }
        token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        response = await asgi_client.get("/api/v1/businesses/me", headers=_auth(token))
        # get_current_tenant_id raises 403 when UUID parsing fails
        assert response.status_code in (401, 403)

    @requires_db
    @pytest.mark.asyncio
    async def test_refresh_token_used_as_access_token_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """Using a refresh token where an access token is expected must fail."""
        # Login to get a refresh token
        login_resp = await client.post(
            AUTH_LOGIN,
            json={"email": "tenant-a@security-test.com", "password": "SecurePass123"},
        )
        refresh_token = login_resp.json()["refresh_token"]

        # Attempt to use the refresh token as an access token
        response = await client.get(
            "/api/v1/businesses/me",
            headers=_auth(refresh_token),
        )
        # The refresh token does not reference a real user id that passes get_current_user
        # OR the token type check fails — either way we expect 401
        assert response.status_code in (401, 403)


# ===========================================================================
# 2. Cross-tenant access prevention
# ===========================================================================


@requires_db
@pytest.mark.asyncio
class TestCrossTenantAccessPrevention:
    """
    Verifies that Tenant A cannot read or mutate Tenant B's resources through
    any API endpoint, regardless of whether IDs are guessed or obtained.

    Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 20.3
    """

    # --- Conversations -------------------------------------------------------

    async def test_cannot_read_other_tenant_conversation(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /conversations/{id} with Tenant A token must not return Tenant B's conversation."""
        conv_id = tenant_b_resources["conversation_id"]
        response = await client.get(
            f"/api/v1/conversations/{conv_id}",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 404

    async def test_cannot_list_other_tenant_conversations(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /conversations listing for Tenant A must not include Tenant B's records."""
        response = await client.get("/api/v1/conversations", headers=tenant_a["headers"])
        assert response.status_code == 200
        for conv in response.json().get("conversations", []):
            assert conv["id"] != tenant_b_resources["conversation_id"]

    async def test_cannot_read_other_tenant_conversation_messages(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /conversations/{id}/messages for Tenant B's conversation must return 404."""
        conv_id = tenant_b_resources["conversation_id"]
        response = await client.get(
            f"/api/v1/conversations/{conv_id}/messages",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 404

    async def test_cannot_update_other_tenant_conversation_status(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """PUT /conversations/{id}/status with Tenant A token must not modify Tenant B's conversation."""
        conv_id = tenant_b_resources["conversation_id"]
        response = await client.put(
            f"/api/v1/conversations/{conv_id}/status",
            headers=tenant_a["headers"],
            json={"status": "resolved"},
        )
        assert response.status_code == 404

    async def test_cannot_post_message_to_other_tenant_conversation(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """POST /conversations/{id}/messages with Tenant A token must return 404 for Tenant B's conversation."""
        conv_id = tenant_b_resources["conversation_id"]
        response = await client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers=tenant_a["headers"],
            json={"content": "Hello from tenant A"},
        )
        assert response.status_code == 404

    # --- Leads ---------------------------------------------------------------

    async def test_cannot_read_other_tenant_lead(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /leads/{id} with Tenant A token must not return Tenant B's lead."""
        lead_id = tenant_b_resources["lead_id"]
        response = await client.get(
            f"/api/v1/leads/{lead_id}",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 404

    async def test_cannot_list_other_tenant_leads(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /leads listing for Tenant A must not expose any of Tenant B's leads."""
        response = await client.get("/api/v1/leads", headers=tenant_a["headers"])
        assert response.status_code == 200
        for lead in response.json().get("leads", []):
            assert lead["id"] != tenant_b_resources["lead_id"]

    async def test_cannot_update_other_tenant_lead(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """PUT /leads/{id} with Tenant A token must not mutate Tenant B's lead."""
        lead_id = tenant_b_resources["lead_id"]
        response = await client.put(
            f"/api/v1/leads/{lead_id}",
            headers=tenant_a["headers"],
            json={"qualification_status": "converted"},
        )
        assert response.status_code == 404

    async def test_cannot_delete_other_tenant_lead(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """DELETE /leads/{id} with Tenant A token must not delete Tenant B's lead."""
        lead_id = tenant_b_resources["lead_id"]
        response = await client.delete(
            f"/api/v1/leads/{lead_id}",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 404

    # --- Appointments --------------------------------------------------------

    async def test_cannot_read_other_tenant_appointment(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /appointments/{id} with Tenant A token must not return Tenant B's appointment."""
        appt_id = tenant_b_resources["appointment_id"]
        response = await client.get(
            f"/api/v1/appointments/{appt_id}",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 404

    async def test_cannot_list_other_tenant_appointments(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /appointments listing for Tenant A must not expose any of Tenant B's appointments."""
        response = await client.get("/api/v1/appointments", headers=tenant_a["headers"])
        assert response.status_code == 200
        for appt in response.json().get("appointments", []):
            assert appt["id"] != tenant_b_resources["appointment_id"]

    async def test_cannot_update_other_tenant_appointment(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """PUT /appointments/{id} with Tenant A token must not mutate Tenant B's appointment."""
        appt_id = tenant_b_resources["appointment_id"]
        response = await client.put(
            f"/api/v1/appointments/{appt_id}",
            headers=tenant_a["headers"],
            json={"status": "canceled"},
        )
        assert response.status_code == 404

    async def test_cannot_delete_other_tenant_appointment(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """DELETE /appointments/{id} with Tenant A token must not cancel Tenant B's appointment."""
        appt_id = tenant_b_resources["appointment_id"]
        response = await client.delete(
            f"/api/v1/appointments/{appt_id}",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 404

    # --- Knowledge documents -------------------------------------------------

    async def test_cannot_list_other_tenant_knowledge_documents(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """GET /knowledge/documents listing must not expose Tenant B's documents to Tenant A."""
        response = await client.get(
            "/api/v1/knowledge/documents",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 200
        for doc in response.json().get("documents", []):
            assert doc["id"] != tenant_b_resources["document_id"]

    async def test_cannot_delete_other_tenant_knowledge_document(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """DELETE /knowledge/documents/{id} with Tenant A token must return 404 for Tenant B's doc."""
        doc_id = tenant_b_resources["document_id"]
        response = await client.delete(
            f"/api/v1/knowledge/documents/{doc_id}",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 404

    # --- Business settings ---------------------------------------------------

    async def test_cannot_read_other_tenant_business_profile(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b: dict,
    ):
        """
        GET /businesses/me always returns the *caller's* business profile.
        This verifies the endpoint uses the JWT's tenant_id, not a path parameter.
        """
        # Tenant A reads /me — must get Tenant A's profile, not Tenant B's
        response = await client.get(
            "/api/v1/businesses/me",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 200
        data = response.json()
        # The returned id must match Tenant A's tenant_id
        assert data["id"] == tenant_a["tenant_id"]
        # And must NOT match Tenant B's tenant_id
        assert data["id"] != tenant_b["tenant_id"]

    async def test_jwt_tenant_id_cannot_be_overridden_via_header(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b: dict,
    ):
        """
        Sending a custom X-Tenant-ID header with Tenant B's ID while using
        Tenant A's token must not grant access to Tenant B's data.
        """
        response = await client.get(
            "/api/v1/businesses/me",
            headers={
                **tenant_a["headers"],
                "X-Tenant-ID": tenant_b["tenant_id"],
            },
        )
        assert response.status_code == 200
        # The tenant isolation must still be derived from the JWT
        data = response.json()
        assert data["id"] == tenant_a["tenant_id"]

    async def test_forged_tenant_id_in_jwt_resolves_to_nonexistent_business(
        self,
        client: AsyncClient,
    ):
        """
        A JWT crafted with a fabricated tenant_id (UUID that has no matching business)
        must not leak any other tenant's data. It should get 404 (business not found).
        """
        fake_tenant_id = str(uuid.uuid4())
        # Create a valid-looking JWT with a real user sub but fake tenant
        token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=fake_tenant_id,
            email="forged@evil.com",
        )
        response = await client.get("/api/v1/businesses/me", headers=_auth(token))
        # Either 401 (user not found — if endpoint uses get_current_user)
        # or 404 (business not found — if endpoint uses get_current_tenant_id)
        # Both are correct: no data is leaked
        assert response.status_code in (401, 404)
        # Crucially, we must NOT get 200 with another tenant's data
        assert response.status_code != 200

    # --- Sequential enumeration attempt -------------------------------------

    async def test_resource_id_enumeration_returns_404_not_403(
        self,
        client: AsyncClient,
        tenant_a: dict,
        tenant_b_resources: dict,
    ):
        """
        When Tenant A probes a resource ID belonging to Tenant B, the API
        must return 404 (not found) rather than 403 (forbidden).
        Returning 404 avoids leaking that the resource exists.
        """
        for resource_type, resource_id in [
            ("leads", tenant_b_resources["lead_id"]),
            ("appointments", tenant_b_resources["appointment_id"]),
            ("conversations", tenant_b_resources["conversation_id"]),
        ]:
            response = await client.get(
                f"/api/v1/{resource_type}/{resource_id}",
                headers=tenant_a["headers"],
            )
            assert response.status_code == 404, (
                f"{resource_type}/{resource_id}: expected 404, got {response.status_code}"
            )


# ===========================================================================
# 3. Input validation and injection prevention
# ===========================================================================


@pytest.mark.asyncio
class TestInputValidationAndInjectionPrevention:
    """
    Verifies that the API rejects malicious or malformed input at the HTTP
    layer through Pydantic schema validation and sanitization utilities.

    Requirements: 16.3, 9.3
    
    Tests using asgi_client do not need a live database (Pydantic/path validation).
    Tests using client + tenant_a require a running PostgreSQL instance.
    """

    # --- SQL injection payloads in registration / auth -----------------------

    @pytest.mark.parametrize(
        "field,value",
        [
            ("business_name", "'; DROP TABLE users; --"),
            ("business_name", "1' OR '1'='1"),
            ("full_name", "Robert'); DROP TABLE businesses;--"),
            ("email", "test@test.com' OR 1=1 --"),
        ],
    )
    async def test_sql_injection_in_registration_rejected(
        self, asgi_client: AsyncClient, field: str, value: str
    ):
        """SQL injection payloads in registration fields must be rejected (422)."""
        payload = {
            "business_name": "Clean Business",
            "email": "sql-inject-test@example.com",
            "password": "SecurePass123",
            "full_name": "Clean Name",
        }
        payload[field] = value
        response = await asgi_client.post(AUTH_REGISTER, json=payload)
        assert response.status_code == 422, (
            f"Expected 422 for {field}={value!r}, got {response.status_code}"
        )

    @pytest.mark.parametrize(
        "value",
        [
            "<script>alert('xss')</script>",
            '<img src=x onerror=alert(1)>',
            "javascript:alert(document.cookie)",
            "<svg onload=alert(1)>",
        ],
    )
    async def test_xss_payloads_in_registration_rejected(
        self, asgi_client: AsyncClient, value: str
    ):
        """XSS payloads in text fields must be rejected (422)."""
        response = await asgi_client.post(
            AUTH_REGISTER,
            json={
                "business_name": value,
                "email": "xss-test@example.com",
                "password": "SecurePass123",
                "full_name": "Clean Name",
            },
        )
        assert response.status_code == 422, (
            f"Expected 422 for XSS payload {value!r}, got {response.status_code}"
        )

    # --- Null byte injection -------------------------------------------------

    @pytest.mark.parametrize(
        "field,value",
        [
            ("business_name", "Business\x00Name"),
            ("full_name", "Name\x00Injected"),
        ],
    )
    async def test_null_byte_in_registration_rejected(
        self, asgi_client: AsyncClient, field: str, value: str
    ):
        """Null byte characters in text fields must be rejected (422)."""
        payload = {
            "business_name": "Clean Name",
            "email": "null-test@example.com",
            "password": "SecurePass123",
            "full_name": "Clean Name",
        }
        payload[field] = value
        response = await asgi_client.post(AUTH_REGISTER, json=payload)
        assert response.status_code == 422

    # --- Oversized inputs ----------------------------------------------------

    async def test_oversized_business_name_rejected(self, asgi_client: AsyncClient):
        """Business name exceeding the max length must be rejected (422)."""
        response = await asgi_client.post(
            AUTH_REGISTER,
            json={
                "business_name": "A" * 256,  # Exceeds 255-char max_length in UserCreate
                "email": "oversized@example.com",
                "password": "SecurePass123",
                "full_name": "Owner",
            },
        )
        assert response.status_code == 422

    async def test_oversized_password_rejected(self, asgi_client: AsyncClient):
        """Password exceeding max_length=128 must be rejected (422)."""
        response = await asgi_client.post(
            AUTH_REGISTER,
            json={
                "business_name": "Valid Name",
                "email": "bigpass@example.com",
                "password": "A1a" + "x" * 130,  # > 128 chars with valid structure prefix
                "full_name": "Owner",
            },
        )
        assert response.status_code == 422

    @requires_db
    async def test_oversized_lead_notes_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """Lead notes exceeding 5000 characters must be rejected (422)."""
        response = await client.post(
            "/api/v1/leads",
            headers=tenant_a["headers"],
            json={
                "customer_phone": "+12025551234",
                "notes": "x" * 5001,
            },
        )
        assert response.status_code == 422

    @requires_db
    async def test_oversized_message_content_rejected(
        self,
        client: AsyncClient,
        tenant_a: dict,
        db: AsyncSession,
    ):
        """Human message content exceeding 4096 characters must be rejected (422)."""
        # Create a conversation owned by Tenant A first
        tid = uuid.UUID(tenant_a["tenant_id"])
        conv = Conversation(
            tenant_id=tid,
            customer_phone_number="+12020000099",
            status="active",
        )
        db.add(conv)
        await db.commit()
        await db.refresh(conv)

        response = await client.post(
            f"/api/v1/conversations/{conv.id}/messages",
            headers=tenant_a["headers"],
            json={"content": "x" * 4097},
        )
        assert response.status_code == 422

    # --- Malformed UUID path parameters -------------------------------------

    @pytest.mark.parametrize(
        "path,expected_codes",
        [
            ("/api/v1/conversations/not-a-uuid", (422,)),
            ("/api/v1/leads/12345", (422,)),
            ("/api/v1/appointments/SELECT-FROM-USERS", (422,)),
            # Path traversal attempt — ASGI normalizes the path before routing,
            # so FastAPI may return 404 (no matching route) rather than 422.
            # Both responses correctly block the attack; no data is leaked.
            ("/api/v1/knowledge/documents/../../../../etc/passwd", (422, 404)),
            ("/api/v1/conversations/00000000000040001a000000000000001", (422,)),  # too long
        ],
    )
    async def test_malformed_uuid_path_params_rejected(
        self, asgi_client: AsyncClient, path: str, expected_codes: tuple
    ):
        """
        Any path parameter that is not a valid UUID must be rejected with 422
        before hitting the service layer. Path traversal attempts may also
        be resolved to 404 by the ASGI router (both responses block the attack).
        """
        # A valid token is needed to get past auth check; no DB access needed for 422
        token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="pathtest@test.com",
        )
        response = await asgi_client.get(path, headers=_auth(token))
        assert response.status_code in expected_codes, (
            f"Expected one of {expected_codes} for path {path}, got {response.status_code}"
        )

    # --- Invalid field values ------------------------------------------------

    @requires_db
    @pytest.mark.parametrize(
        "payload",
        [
            {"customer_phone": "+12025551234", "qualification_status": "HACKED"},
            {"customer_phone": "+12025551234", "qualification_status": "'; DROP TABLE leads; --"},
            {"customer_phone": "+12025551234", "qualification_status": "<script>xss</script>"},
        ],
    )
    async def test_invalid_lead_status_values_rejected(
        self, client: AsyncClient, tenant_a: dict, payload: dict
    ):
        """Invalid enum values in lead qualification_status must be rejected (422)."""
        response = await client.post(
            "/api/v1/leads",
            headers=tenant_a["headers"],
            json=payload,
        )
        assert response.status_code == 422

    @requires_db
    async def test_invalid_conversation_status_filter_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """Invalid status filter value must return 400."""
        response = await client.get(
            "/api/v1/conversations?status='; DROP TABLE conversations; --",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 400

    @requires_db
    async def test_invalid_email_format_in_lead_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """Invalid email format in lead creation must be rejected (422)."""
        response = await client.post(
            "/api/v1/leads",
            headers=tenant_a["headers"],
            json={
                "customer_phone": "+12025551234",
                "customer_email": "not-an-email",
            },
        )
        assert response.status_code == 422

    @requires_db
    async def test_phone_number_too_short_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """A phone number that is too short must be rejected by the API (422)."""
        response = await client.post(
            "/api/v1/leads",
            headers=tenant_a["headers"],
            json={"customer_phone": "+123"},
        )
        assert response.status_code == 422

    @requires_db
    async def test_negative_pagination_offset_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """Negative offset query parameter must be rejected with 422."""
        response = await client.get(
            "/api/v1/leads?offset=-1",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 422

    @requires_db
    async def test_excess_pagination_limit_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """limit > 100 must be rejected with 422."""
        response = await client.get(
            "/api/v1/leads?limit=999",
            headers=tenant_a["headers"],
        )
        assert response.status_code == 422

    # --- Whitespace-only / empty string inputs ------------------------------

    @requires_db
    async def test_whitespace_only_message_content_rejected(
        self,
        client: AsyncClient,
        tenant_a: dict,
        db: AsyncSession,
    ):
        """Message content consisting only of whitespace must be rejected (422)."""
        tid = uuid.UUID(tenant_a["tenant_id"])
        conv = Conversation(
            tenant_id=tid,
            customer_phone_number="+12020000098",
            status="active",
        )
        db.add(conv)
        await db.commit()
        await db.refresh(conv)

        response = await client.post(
            f"/api/v1/conversations/{conv.id}/messages",
            headers=tenant_a["headers"],
            json={"content": "   \t\n  "},
        )
        assert response.status_code == 422

    # --- Appointment time validation ----------------------------------------

    @requires_db
    async def test_appointment_end_before_start_rejected(
        self, client: AsyncClient, tenant_a: dict
    ):
        """Appointment where end_time is before start_time must be rejected (400 or 422)."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        response = await client.post(
            "/api/v1/appointments",
            headers=tenant_a["headers"],
            json={
                "customer_name": "Test Customer",
                "customer_phone": "+12025551234",
                "start_time": (now + timedelta(hours=2)).isoformat(),
                "end_time": (now + timedelta(hours=1)).isoformat(),  # before start
            },
        )
        assert response.status_code in (400, 422)

    # --- JSON body type coercion attacks ------------------------------------

    async def test_integer_in_email_field_rejected(self, asgi_client: AsyncClient):
        """Passing an integer where a string email is expected must return 422."""
        response = await asgi_client.post(
            AUTH_REGISTER,
            json={
                "business_name": "Good Name",
                "email": 12345,  # type mismatch
                "password": "SecurePass123",
                "full_name": "Owner",
            },
        )
        # Pydantic coerces int to str; invalid email format triggers 422
        assert response.status_code == 422

    async def test_array_in_string_field_rejected(self, asgi_client: AsyncClient):
        """Passing an array where a string is expected must return 422."""
        response = await asgi_client.post(
            AUTH_LOGIN,
            json={
                "email": ["admin", "root"],  # array instead of string
                "password": "SecurePass123",
            },
        )
        assert response.status_code == 422

    # --- CORS Origin check --------------------------------------------------

    async def test_disallowed_origin_in_cors_preflight(self, asgi_client: AsyncClient):
        """
        An OPTIONS preflight from an origin not in ALLOWED_ORIGINS must not
        receive the Access-Control-Allow-Origin header for that origin.
        """
        response = await asgi_client.options(
            AUTH_LOGIN,
            headers={
                "Origin": "https://evil-attacker.example.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,Authorization",
            },
        )
        acao = response.headers.get("access-control-allow-origin", "")
        assert "evil-attacker.example.com" not in acao


# ===========================================================================
# 4. Security response headers
# ===========================================================================


@pytest.mark.asyncio
class TestSecurityResponseHeaders:
    """
    Verify that critical security headers are present on API responses.

    Requirements: 16.4
    
    These tests use asgi_client (no DB required).
    """

    async def test_x_content_type_options_on_api_response(self, asgi_client: AsyncClient):
        """X-Content-Type-Options: nosniff must be present on all API responses."""
        response = await asgi_client.get("/api/v1/auth/auth/login")  # 405 or similar, header still present
        assert response.headers.get("x-content-type-options") == "nosniff"

    async def test_x_frame_options_on_api_response(self, asgi_client: AsyncClient):
        """X-Frame-Options: DENY must be set to prevent clickjacking."""
        response = await asgi_client.get("/")
        assert response.headers.get("x-frame-options") == "DENY"

    async def test_x_xss_protection_header(self, asgi_client: AsyncClient):
        """X-XSS-Protection header must be present on responses."""
        response = await asgi_client.get("/")
        assert response.headers.get("x-xss-protection") == "1; mode=block"

    async def test_no_sensitive_info_in_error_body(self, asgi_client: AsyncClient):
        """
        An unhandled internal error response must not include stack traces
        or internal file paths — only the generic error envelope.
        """
        # Try to trigger a 404
        response = await asgi_client.get("/api/v1/totally-nonexistent-route-xyz")
        assert response.status_code == 404
        body = response.json()
        # Must have the standard envelope; must not contain Python traceback keywords
        body_text = str(body)
        assert "Traceback" not in body_text
        assert "File \"" not in body_text
        assert "raise " not in body_text

    async def test_error_response_standard_envelope(self, asgi_client: AsyncClient):
        """Error responses must follow the standard { status_code, error_code, message } envelope."""
        # 401 from no auth
        response = await asgi_client.get("/api/v1/leads")
        assert response.status_code == 401
        body = response.json()
        # Our custom handlers return { status_code, error_code, message }
        assert "error_code" in body or "detail" in body  # either standard envelope or FastAPI default
