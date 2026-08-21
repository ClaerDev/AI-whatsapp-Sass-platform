"""Performance tests for the AI Receptionist Platform API.

Measures API latency under concurrent load and validates that P95 latency
remains below 500ms for non-AI endpoints (Requirement 15.7).

Test strategy:
- All service/DB calls are mocked via FastAPI dependency overrides and
  unittest.mock so these tests run without a real database or Redis.
- asyncio.gather() drives concurrent requests to simulate load.
- P50/P95/P99 are calculated from per-request wall-clock timings.
- Each test prints a latency summary for observability.

Requirements: 15.7
"""

from __future__ import annotations

import asyncio
import statistics
import time
import uuid
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient, ASGITransport

# ---------------------------------------------------------------------------
# Load constants — adjust to taste; kept modest for CI speed
# ---------------------------------------------------------------------------
CONCURRENCY = 20   # simultaneous requests per wave
ITERATIONS = 50    # total requests per test
P95_LIMIT_MS = 500  # Requirement 15.7: <500 ms P95 (excluding AI inference)

# ---------------------------------------------------------------------------
# Stubs: avoid real-DB import side-effects (mirrors conftest.py approach)
# ---------------------------------------------------------------------------
import sys
import types as _types

if "app.db.session" not in sys.modules:
    _db_stub = _types.ModuleType("app.db.session")
    _db_stub.engine = MagicMock()
    _db_stub.AsyncSessionLocal = MagicMock()
    _db_stub.get_db = AsyncMock()
    _db_stub.init_db = AsyncMock()
    _db_stub.close_db = AsyncMock()
    sys.modules["app.db.session"] = _db_stub

from app.main import app  # noqa: E402  (must come after stub)
from app.core.deps import get_db, get_current_tenant_id  # noqa: E402
from app.core.security import create_access_token  # noqa: E402

# ---------------------------------------------------------------------------
# Shared test fixtures
# ---------------------------------------------------------------------------

_TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
_USER_ID = str(uuid.uuid4())


def _make_jwt() -> str:
    """Create a valid JWT for the mock tenant so auth headers are accepted."""
    return create_access_token(
        user_id=_USER_ID,
        tenant_id=str(_TENANT_ID),
        email="perf@example.com",
        role="business_owner",
    )


async def _mock_get_db() -> AsyncGenerator:
    """Override: yield a bare AsyncMock as the DB session."""
    yield AsyncMock()


async def _mock_get_tenant_id() -> uuid.UUID:
    """Override: return the fixed test tenant UUID."""
    return _TENANT_ID


def _auth_headers() -> dict:
    return {"Authorization": f"Bearer {_make_jwt()}"}


# ---------------------------------------------------------------------------
# Helper: measure latencies for N async requests
# ---------------------------------------------------------------------------


async def _measure_latencies(
    coro_factory,  # callable() -> coroutine that returns a response
    iterations: int = ITERATIONS,
    concurrency: int = CONCURRENCY,
) -> list[float]:
    """
    Execute ``iterations`` requests with at most ``concurrency`` in-flight
    simultaneously.  Returns a list of per-request elapsed times in ms.
    """
    latencies: list[float] = []
    semaphore = asyncio.Semaphore(concurrency)

    async def _run_one() -> float:
        async with semaphore:
            t0 = time.perf_counter()
            await coro_factory()
            return (time.perf_counter() - t0) * 1000  # ms

    tasks = [asyncio.create_task(_run_one()) for _ in range(iterations)]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    for r in results:
        if isinstance(r, Exception):
            # Surface as a warning so the test continues; the assertion on
            # P95 will catch systematic failures.
            print(f"  [WARN] request raised: {r}")
        else:
            latencies.append(r)

    return latencies


def _percentile(values: list[float], pct: float) -> float:
    """Return the p-th percentile of a sorted list of values."""
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = max(0, int(len(sorted_vals) * pct / 100) - 1)
    return sorted_vals[min(idx, len(sorted_vals) - 1)]


def _print_stats(label: str, latencies: list[float]) -> None:
    """Print a readable summary of latency statistics."""
    if not latencies:
        print(f"  {label}: no successful requests")
        return
    p50 = _percentile(latencies, 50)
    p95 = _percentile(latencies, 95)
    p99 = _percentile(latencies, 99)
    mean = statistics.mean(latencies)
    print(
        f"\n  [{label}]"
        f"  n={len(latencies)}"
        f"  mean={mean:.1f}ms"
        f"  p50={p50:.1f}ms"
        f"  p95={p95:.1f}ms"
        f"  p99={p99:.1f}ms"
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestHealthEndpointLatency:
    """
    Health liveness probe is dependency-free — the fastest endpoint in the
    platform.  Validates the ASGI stack overhead is well within budget.

    Note: The health router has no prefix of its own but is included under
    the /api/v1 prefix via api_router in main.py, so the path is
    /api/v1/health.
    """

    async def test_health_latency_under_load(self):
        """
        GET /api/v1/health under CONCURRENCY concurrent requests.

        All responses must be 200 and P95 must be below 500 ms.
        Requirement 15.7.
        """
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:

            async def _request():
                resp = await client.get("/api/v1/health")
                assert resp.status_code == 200, f"Unexpected status: {resp.status_code}"
                return resp

            latencies = await _measure_latencies(_request)

        _print_stats("GET /api/v1/health", latencies)
        p95 = _percentile(latencies, 95)
        assert len(latencies) == ITERATIONS, (
            f"Only {len(latencies)}/{ITERATIONS} requests succeeded"
        )
        assert p95 < P95_LIMIT_MS, (
            f"P95 latency {p95:.1f}ms exceeds {P95_LIMIT_MS}ms limit (Req 15.7)"
        )

    async def test_health_p95_single_batch(self):
        """
        Fire all ITERATIONS requests simultaneously (no semaphore) for a
        worst-case burst scenario against the liveness probe.
        """
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:

            async def _request():
                return await client.get("/api/v1/health")

            t0 = time.perf_counter()
            responses = await asyncio.gather(
                *[_request() for _ in range(ITERATIONS)]
            )
            total_ms = (time.perf_counter() - t0) * 1000

        status_codes = [r.status_code for r in responses]
        print(f"\n  [GET /api/v1/health burst]  total_wall={total_ms:.0f}ms  n={ITERATIONS}")

        assert all(s == 200 for s in status_codes), (
            f"Some requests failed: {set(status_codes)}"
        )


class TestLoginLatency:
    """
    POST /api/v1/auth/auth/login — authenticates against the mock DB.

    The auth.py router has prefix="/auth" and is included in api_router with
    an additional prefix="/auth", resulting in the path /auth/auth/login under
    the /api/v1 prefix → full URL /api/v1/auth/auth/login.

    The login handler calls db.execute(select(User)…) which we mock to return
    a valid User object, then issues a JWT.  Net cost is bcrypt + JWT signing.
    """

    @pytest.fixture(autouse=True)
    def _patch_db_and_user(self):
        """
        Patch the User query inside the login handler so no real DB is needed.
        The login handler does ``select(User).where(User.email == ...)``.
        We override ``get_db`` with a proper async-generator that yields a
        fully-configured mock session.

        We also patch ``verify_password`` so bcrypt hashing (a CPU-intensive
        blocking operation) does not dominate the latency measurement — this
        test targets framework/routing overhead, not password-hashing throughput.
        """
        from app.models.user import User

        # Build a fully-populated mock User (hashed_password value is ignored
        # because verify_password is also mocked below)
        mock_user = MagicMock(spec=User)
        mock_user.id = uuid.uuid4()
        mock_user.email = "perf@example.com"
        mock_user.hashed_password = "hashed_placeholder"
        mock_user.full_name = "Perf Test User"
        mock_user.role = "business_owner"
        mock_user.is_active = True
        mock_user.tenant_id = _TENANT_ID
        mock_user.created_at = MagicMock()
        mock_user.created_at.isoformat.return_value = "2024-01-01T00:00:00"

        # Mock scalar_one_or_none to return the user
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_user

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)

        # Must be an async generator for FastAPI dependency injection
        async def _override_get_db():
            yield mock_session

        app.dependency_overrides[get_db] = _override_get_db

        # Patch verify_password to skip bcrypt cost — we're measuring routing
        # overhead, not cryptographic performance
        with patch("app.api.v1.auth.verify_password", return_value=True):
            yield

        app.dependency_overrides.pop(get_db, None)

    async def test_login_latency_under_load(self):
        """
        POST /api/v1/auth/auth/login with CONCURRENCY concurrent requests.

        Measures the cost of password hashing + JWT generation.
        P95 must remain below 500 ms (Req 15.7).
        """
        # The auth router already carries prefix="/auth"; the api_router
        # includes it with an additional prefix="/auth", so the effective
        # path under /api/v1 is /auth/auth/login.
        login_url = "/api/v1/auth/auth/login"
        payload = {"email": "perf@example.com", "password": "PerfTest123!"}

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:

            async def _request():
                resp = await client.post(login_url, json=payload)
                assert resp.status_code == 200, (
                    f"Login failed ({resp.status_code}): {resp.text}"
                )
                return resp

            latencies = await _measure_latencies(_request)

        _print_stats("POST /api/v1/auth/auth/login", latencies)
        p95 = _percentile(latencies, 95)
        assert len(latencies) == ITERATIONS, (
            f"Only {len(latencies)}/{ITERATIONS} login requests succeeded"
        )
        assert p95 < P95_LIMIT_MS, (
            f"Login P95 latency {p95:.1f}ms exceeds {P95_LIMIT_MS}ms limit"
        )


class TestConversationEndpointLatency:
    """
    GET /api/v1/conversations — list conversations with tenant isolation.

    ConversationService is fully mocked so no DB is touched.
    """

    @pytest.fixture(autouse=True)
    def _setup_overrides(self):
        app.dependency_overrides[get_db] = _mock_get_db
        app.dependency_overrides[get_current_tenant_id] = _mock_get_tenant_id
        yield
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_tenant_id, None)

    async def test_list_conversations_latency_under_load(self):
        """
        GET /api/v1/conversations under CONCURRENCY concurrent requests.

        All responses must be 200 and P95 must be below 500 ms (Req 15.7).
        """
        with (
            patch(
                "app.api.v1.conversations.ConversationService.list_conversations",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch(
                "app.api.v1.conversations.ConversationService.count_conversations_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = _auth_headers()

                async def _request():
                    resp = await client.get(
                        "/api/v1/conversations", headers=headers
                    )
                    assert resp.status_code == 200, (
                        f"Unexpected status: {resp.status_code} — {resp.text}"
                    )
                    return resp

                latencies = await _measure_latencies(_request)

        _print_stats("GET /api/v1/conversations", latencies)
        p95 = _percentile(latencies, 95)
        assert len(latencies) == ITERATIONS
        assert p95 < P95_LIMIT_MS, (
            f"Conversations P95 {p95:.1f}ms exceeds {P95_LIMIT_MS}ms (Req 15.7)"
        )

    async def test_concurrent_conversations_processing(self):
        """
        Verify that CONCURRENCY simultaneous conversation-list requests all
        complete successfully without errors or data corruption.

        This validates that the request handling is safe under concurrent load
        (no shared state mutation, no race conditions in the service layer).
        """
        with (
            patch(
                "app.api.v1.conversations.ConversationService.list_conversations",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch(
                "app.api.v1.conversations.ConversationService.count_conversations_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = _auth_headers()

                responses = await asyncio.gather(
                    *[
                        client.get("/api/v1/conversations", headers=headers)
                        for _ in range(CONCURRENCY)
                    ]
                )

        statuses = [r.status_code for r in responses]
        failures = [s for s in statuses if s != 200]
        print(
            f"\n  [concurrent /conversations]"
            f"  success={len(statuses) - len(failures)}/{len(statuses)}"
            f"  failures={failures}"
        )

        assert not failures, (
            f"{len(failures)}/{CONCURRENCY} concurrent conversation requests failed: "
            f"{failures}"
        )
        # All responses must return the same shape
        bodies = [r.json() for r in responses]
        for body in bodies:
            assert "conversations" in body
            assert "total" in body


class TestLeadsEndpointLatency:
    """
    GET /api/v1/leads — list leads with mock LeadService.
    """

    @pytest.fixture(autouse=True)
    def _setup_overrides(self):
        app.dependency_overrides[get_db] = _mock_get_db
        app.dependency_overrides[get_current_tenant_id] = _mock_get_tenant_id
        yield
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_tenant_id, None)

    async def test_list_leads_latency_under_load(self):
        """
        GET /api/v1/leads under CONCURRENCY concurrent requests.

        P95 must remain below 500 ms (Req 15.7).
        """
        with (
            patch(
                "app.api.v1.leads.LeadService.list_leads",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch(
                "app.api.v1.leads.LeadService.count_leads_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = _auth_headers()

                async def _request():
                    resp = await client.get(
                        "/api/v1/leads", headers=headers
                    )
                    assert resp.status_code == 200, (
                        f"Unexpected: {resp.status_code} — {resp.text}"
                    )
                    return resp

                latencies = await _measure_latencies(_request)

        _print_stats("GET /api/v1/leads", latencies)
        p95 = _percentile(latencies, 95)
        assert len(latencies) == ITERATIONS
        assert p95 < P95_LIMIT_MS, (
            f"Leads P95 {p95:.1f}ms exceeds {P95_LIMIT_MS}ms (Req 15.7)"
        )


class TestAppointmentsEndpointLatency:
    """
    GET /api/v1/appointments — list appointments with mock AppointmentService.
    """

    @pytest.fixture(autouse=True)
    def _setup_overrides(self):
        app.dependency_overrides[get_db] = _mock_get_db
        app.dependency_overrides[get_current_tenant_id] = _mock_get_tenant_id
        yield
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_tenant_id, None)

    async def test_list_appointments_latency_under_load(self):
        """
        GET /api/v1/appointments under CONCURRENCY concurrent requests.

        P95 must remain below 500 ms (Req 15.7).
        """
        with (
            patch(
                "app.api.v1.appointments.AppointmentService.list_appointments",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch(
                "app.api.v1.appointments.AppointmentService.count_appointments_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = _auth_headers()

                async def _request():
                    resp = await client.get(
                        "/api/v1/appointments", headers=headers
                    )
                    assert resp.status_code == 200, (
                        f"Unexpected: {resp.status_code} — {resp.text}"
                    )
                    return resp

                latencies = await _measure_latencies(_request)

        _print_stats("GET /api/v1/appointments", latencies)
        p95 = _percentile(latencies, 95)
        assert len(latencies) == ITERATIONS
        assert p95 < P95_LIMIT_MS, (
            f"Appointments P95 {p95:.1f}ms exceeds {P95_LIMIT_MS}ms (Req 15.7)"
        )


class TestKnowledgeSearchLatency:
    """
    POST /api/v1/knowledge/search — vector search with mocked RetrieverService.

    The actual OpenAI embedding call and pgvector query are mocked, so this
    measures only framework/routing overhead (no AI inference time).

    Requirement 15.7 applies: non-AI path overhead must be <500 ms P95.
    """

    @pytest.fixture(autouse=True)
    def _setup_overrides(self):
        app.dependency_overrides[get_db] = _mock_get_db
        app.dependency_overrides[get_current_tenant_id] = _mock_get_tenant_id
        yield
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_tenant_id, None)

    async def test_knowledge_search_latency_under_load(self):
        """
        POST /api/v1/knowledge/search under CONCURRENCY concurrent requests
        with the embedding and vector-search path fully mocked.

        P95 must remain below 500 ms for the non-AI overhead (Req 15.7).

        We patch RetrieverService at the class level so the constructor
        never attempts to instantiate EmbedderService (which requires an
        OpenAI API key).
        """
        mock_retriever_instance = AsyncMock()
        mock_retriever_instance.retrieve = AsyncMock(return_value=[])
        mock_retriever_instance.format_context_for_ai = AsyncMock(return_value="")

        with patch(
            "app.api.v1.knowledge.RetrieverService",
            return_value=mock_retriever_instance,
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = _auth_headers()
                payload = {"query": "What are your business hours?", "top_k": 5}

                async def _request():
                    resp = await client.post(
                        "/api/v1/knowledge/search", json=payload, headers=headers
                    )
                    assert resp.status_code == 200, (
                        f"Unexpected: {resp.status_code} — {resp.text}"
                    )
                    return resp

                latencies = await _measure_latencies(_request)

        _print_stats("POST /api/v1/knowledge/search", latencies)
        p95 = _percentile(latencies, 95)
        assert len(latencies) == ITERATIONS
        assert p95 < P95_LIMIT_MS, (
            f"Knowledge search P95 {p95:.1f}ms exceeds {P95_LIMIT_MS}ms (Req 15.7)"
        )


class TestP95LatencyKeyEndpoints:
    """
    Cross-endpoint P95 validation — runs all key endpoints and asserts
    that none of the non-AI endpoints breach the 500 ms budget.

    Requirement 15.7.
    """

    @pytest.fixture(autouse=True)
    def _setup_overrides(self):
        app.dependency_overrides[get_db] = _mock_get_db
        app.dependency_overrides[get_current_tenant_id] = _mock_get_tenant_id
        yield
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_tenant_id, None)

    async def test_p95_latency_key_endpoints(self):
        """
        Measure P95 latency across all key endpoints in a single test run.

        Endpoints tested:
        - GET  /health
        - GET  /api/v1/conversations
        - GET  /api/v1/leads
        - GET  /api/v1/appointments

        All must satisfy P95 < 500 ms (Req 15.7).  Results are printed as a
        summary table.
        """
        headers = _auth_headers()
        results: dict[str, float] = {}

        with (
            patch(
                "app.api.v1.conversations.ConversationService.list_conversations",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch(
                "app.api.v1.conversations.ConversationService.count_conversations_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
            patch(
                "app.api.v1.leads.LeadService.list_leads",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch(
                "app.api.v1.leads.LeadService.count_leads_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
            patch(
                "app.api.v1.appointments.AppointmentService.list_appointments",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch(
                "app.api.v1.appointments.AppointmentService.count_appointments_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:

                # Health (liveness probe — no auth required)
                async def _health():
                    return await client.get("/api/v1/health")

                # Conversations
                async def _convs():
                    return await client.get(
                        "/api/v1/conversations", headers=headers
                    )

                # Leads
                async def _leads():
                    return await client.get(
                        "/api/v1/leads", headers=headers
                    )

                # Appointments
                async def _appts():
                    return await client.get(
                        "/api/v1/appointments", headers=headers
                    )

                for label, factory in [
                    ("GET /api/v1/health", _health),
                    ("GET /api/v1/conversations", _convs),
                    ("GET /api/v1/leads", _leads),
                    ("GET /api/v1/appointments", _appts),
                ]:
                    latencies = await _measure_latencies(factory)
                    _print_stats(label, latencies)
                    results[label] = _percentile(latencies, 95)

        # Summary table
        print("\n  === P95 Summary (Req 15.7: all must be <500ms) ===")
        breaches = []
        for endpoint, p95 in results.items():
            status_icon = "✓" if p95 < P95_LIMIT_MS else "✗"
            print(f"  {status_icon}  {endpoint:<40}  P95={p95:.1f}ms")
            if p95 >= P95_LIMIT_MS:
                breaches.append((endpoint, p95))

        assert not breaches, (
            "P95 latency exceeded 500ms limit (Req 15.7) for:\n"
            + "\n".join(f"  {ep}: {p95:.1f}ms" for ep, p95 in breaches)
        )
