"""Tests for task 27.1 — Input Validation, Sanitization, and Rate Limiting.

Covers:
- app/utils/sanitization.py (null bytes, length limits, injection detection, HTML escape)
- app/schemas/validators.py (new validators: no null bytes, safe string, uuid)
- app/schemas/lead.py (null-byte rejection in free-text fields)
- app/schemas/conversation.py (null-byte rejection in message content)
- app/schemas/auth.py (safe-string validation on names)
- app/core/rate_limiting.py (limiter construction, key functions, 429 handler)
- app/middleware/security_headers_middleware.py (header injection on responses)

Rate-limit enforcement (429 after N requests) is tested via TestClient
without a real database because the limiter operates at middleware level
and does not touch the DB.

Requirements: 16.3, 15.6
"""

import pytest
from unittest.mock import MagicMock
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Sanitization utilities
# ---------------------------------------------------------------------------


class TestSanitizeString:
    """Tests for app.utils.sanitization.sanitize_string."""

    def test_strips_whitespace(self):
        from app.utils.sanitization import sanitize_string
        assert sanitize_string("  hello  ") == "hello"

    def test_returns_none_for_none(self):
        from app.utils.sanitization import sanitize_string
        assert sanitize_string(None) is None

    def test_rejects_null_byte(self):
        from app.utils.sanitization import sanitize_string
        with pytest.raises(ValueError, match="null bytes"):
            sanitize_string("bad\x00value")

    def test_rejects_embedded_null_byte(self):
        from app.utils.sanitization import sanitize_string
        with pytest.raises(ValueError, match="null bytes"):
            sanitize_string("prefix\x00suffix")

    def test_rejects_string_exceeding_max_length(self):
        from app.utils.sanitization import sanitize_string
        with pytest.raises(ValueError, match="exceeds maximum length"):
            sanitize_string("a" * 101, max_length=100)

    def test_accepts_string_at_max_length(self):
        from app.utils.sanitization import sanitize_string
        value = "a" * 100
        assert sanitize_string(value, max_length=100) == value

    def test_uses_custom_field_name_in_error(self):
        from app.utils.sanitization import sanitize_string
        with pytest.raises(ValueError, match="myField"):
            sanitize_string("a" * 5, max_length=3, field_name="myField")

    def test_empty_string_after_strip_is_allowed(self):
        from app.utils.sanitization import sanitize_string
        # Empty string is technically valid (not None); caller enforces min_length
        result = sanitize_string("   ")
        assert result == ""


class TestCheckInjectionPatterns:
    """Tests for app.utils.sanitization.check_injection_patterns."""

    def test_returns_value_for_safe_string(self):
        from app.utils.sanitization import check_injection_patterns
        assert check_injection_patterns("Hello, world!") == "Hello, world!"

    def test_rejects_sql_select_keyword(self):
        from app.utils.sanitization import check_injection_patterns
        with pytest.raises(ValueError, match="not allowed"):
            check_injection_patterns("SELECT * FROM users")

    def test_rejects_sql_drop_keyword(self):
        from app.utils.sanitization import check_injection_patterns
        with pytest.raises(ValueError, match="not allowed"):
            check_injection_patterns("'; DROP TABLE users; --")

    def test_rejects_sql_union_keyword(self):
        from app.utils.sanitization import check_injection_patterns
        with pytest.raises(ValueError, match="not allowed"):
            check_injection_patterns("1 UNION SELECT password FROM users")

    def test_rejects_script_tag(self):
        from app.utils.sanitization import check_injection_patterns
        with pytest.raises(ValueError):
            check_injection_patterns("<script>alert('xss')</script>")

    def test_rejects_javascript_protocol(self):
        from app.utils.sanitization import check_injection_patterns
        with pytest.raises(ValueError, match="disallowed"):
            check_injection_patterns("javascript:alert(1)")

    def test_rejects_onerror_event_handler(self):
        from app.utils.sanitization import check_injection_patterns
        with pytest.raises(ValueError, match="disallowed"):
            check_injection_patterns('<img onerror="alert(1)">')

    def test_returns_none_for_none(self):
        from app.utils.sanitization import check_injection_patterns
        assert check_injection_patterns(None) is None

    def test_can_disable_sql_check(self):
        from app.utils.sanitization import check_injection_patterns
        # With check_sql=False, SQL keywords should not raise
        result = check_injection_patterns("SELECT name", check_sql=False)
        assert result == "SELECT name"

    def test_can_disable_xss_check(self):
        from app.utils.sanitization import check_injection_patterns
        result = check_injection_patterns("<script>", check_xss=False)
        assert result == "<script>"


class TestEscapeHtml:
    """Tests for app.utils.sanitization.escape_html."""

    def test_escapes_lt_gt(self):
        from app.utils.sanitization import escape_html
        assert escape_html("<script>") == "&lt;script&gt;"

    def test_escapes_ampersand(self):
        from app.utils.sanitization import escape_html
        assert escape_html("a & b") == "a &amp; b"

    def test_escapes_quotes(self):
        from app.utils.sanitization import escape_html
        assert escape_html('"hello"') == "&quot;hello&quot;"

    def test_returns_none_for_none(self):
        from app.utils.sanitization import escape_html
        assert escape_html(None) is None

    def test_plain_text_unchanged(self):
        from app.utils.sanitization import escape_html
        assert escape_html("Hello world") == "Hello world"


class TestSanitizeAndValidate:
    """Tests for app.utils.sanitization.sanitize_and_validate (combined)."""

    def test_valid_plain_text(self):
        from app.utils.sanitization import sanitize_and_validate
        result = sanitize_and_validate("  Hello there  ")
        assert result == "Hello there"

    def test_rejects_null_bytes(self):
        from app.utils.sanitization import sanitize_and_validate
        with pytest.raises(ValueError):
            sanitize_and_validate("bad\x00")

    def test_rejects_script_injection(self):
        from app.utils.sanitization import sanitize_and_validate
        with pytest.raises(ValueError):
            sanitize_and_validate("<script>alert(1)</script>")

    def test_rejects_sql_injection(self):
        from app.utils.sanitization import sanitize_and_validate
        with pytest.raises(ValueError):
            sanitize_and_validate("'; DROP TABLE users; --")


# ---------------------------------------------------------------------------
# Validator helpers (schemas/validators.py)
# ---------------------------------------------------------------------------


class TestValidateNoNullBytes:
    def test_clean_string_passes(self):
        from app.schemas.validators import validate_no_null_bytes
        assert validate_no_null_bytes("hello") == "hello"

    def test_null_byte_raises(self):
        from app.schemas.validators import validate_no_null_bytes
        with pytest.raises(ValueError, match="null bytes"):
            validate_no_null_bytes("bad\x00value")

    def test_none_returns_none(self):
        from app.schemas.validators import validate_no_null_bytes
        assert validate_no_null_bytes(None) is None


class TestValidateSafeString:
    def test_strips_whitespace(self):
        from app.schemas.validators import validate_safe_string
        assert validate_safe_string("  hi  ") == "hi"

    def test_rejects_null_byte(self):
        from app.schemas.validators import validate_safe_string
        with pytest.raises(ValueError, match="null bytes"):
            validate_safe_string("hi\x00there")

    def test_rejects_oversized_string(self):
        from app.schemas.validators import validate_safe_string
        with pytest.raises(ValueError, match="exceeds maximum length"):
            validate_safe_string("x" * 51, field_name="f", max_length=50)

    def test_none_returns_none(self):
        from app.schemas.validators import validate_safe_string
        assert validate_safe_string(None) is None


class TestValidateUuidString:
    def test_valid_uuid_v4(self):
        from app.schemas.validators import validate_uuid_string
        uid = "123e4567-e89b-42d3-a456-426614174000"
        assert validate_uuid_string(uid) == uid.lower()

    def test_rejects_non_uuid(self):
        from app.schemas.validators import validate_uuid_string
        with pytest.raises(ValueError, match="Invalid UUID"):
            validate_uuid_string("not-a-uuid")

    def test_rejects_uuid_v1(self):
        from app.schemas.validators import validate_uuid_string
        # UUID v1 — version digit is '1', not '4'
        with pytest.raises(ValueError, match="Invalid UUID"):
            validate_uuid_string("550e8400-e29b-11d4-a716-446655440000")

    def test_none_returns_none(self):
        from app.schemas.validators import validate_uuid_string
        assert validate_uuid_string(None) is None

    def test_strips_whitespace(self):
        from app.schemas.validators import validate_uuid_string
        uid = "123e4567-e89b-42d3-a456-426614174000"
        assert validate_uuid_string(f"  {uid}  ") == uid.lower()


# ---------------------------------------------------------------------------
# Phone number validation (existing validator — regression tests)
# ---------------------------------------------------------------------------


class TestValidatePhoneNumber:
    def test_valid_e164_with_plus(self):
        from app.schemas.validators import validate_phone_number
        assert validate_phone_number("+12025551234") == "+12025551234"

    def test_valid_local_digits(self):
        from app.schemas.validators import validate_phone_number
        assert validate_phone_number("1234567") == "1234567"

    def test_rejects_too_short(self):
        from app.schemas.validators import validate_phone_number
        with pytest.raises(ValueError, match="Invalid phone number format"):
            validate_phone_number("123")

    def test_rejects_leading_zero(self):
        from app.schemas.validators import validate_phone_number
        with pytest.raises(ValueError, match="Invalid phone number format"):
            validate_phone_number("+01234567890")

    def test_rejects_empty_string(self):
        from app.schemas.validators import validate_phone_number
        with pytest.raises(ValueError, match="empty"):
            validate_phone_number("")

    def test_strips_whitespace(self):
        from app.schemas.validators import validate_phone_number
        assert validate_phone_number("  +12025551234  ") == "+12025551234"

    def test_none_returns_none(self):
        from app.schemas.validators import validate_phone_number
        assert validate_phone_number(None) is None


# ---------------------------------------------------------------------------
# Pydantic schema validation — Lead
# ---------------------------------------------------------------------------


class TestLeadCreateValidation:
    def test_valid_lead(self):
        from app.schemas.lead import LeadCreate
        lead = LeadCreate(customer_phone="+12025551234")
        assert lead.customer_phone == "+12025551234"

    def test_rejects_null_byte_in_notes(self):
        from app.schemas.lead import LeadCreate
        with pytest.raises(Exception):  # ValidationError from Pydantic
            LeadCreate(customer_phone="+12025551234", notes="bad\x00note")

    def test_rejects_null_byte_in_name(self):
        from app.schemas.lead import LeadCreate
        with pytest.raises(Exception):
            LeadCreate(customer_phone="+12025551234", customer_name="Name\x00X")

    def test_rejects_null_byte_in_service_interest(self):
        from app.schemas.lead import LeadCreate
        with pytest.raises(Exception):
            LeadCreate(customer_phone="+12025551234", service_interest="srv\x00")

    def test_rejects_oversized_notes(self):
        from app.schemas.lead import LeadCreate
        with pytest.raises(Exception):
            # notes max_length is 5000
            LeadCreate(customer_phone="+12025551234", notes="x" * 5001)

    def test_rejects_bad_phone(self):
        from app.schemas.lead import LeadCreate
        with pytest.raises(Exception):
            LeadCreate(customer_phone="abc")

    def test_default_qualification_status(self):
        from app.schemas.lead import LeadCreate
        lead = LeadCreate(customer_phone="+12025551234")
        assert lead.qualification_status == "new"


class TestLeadUpdateValidation:
    def test_rejects_null_byte_in_notes(self):
        from app.schemas.lead import LeadUpdate
        with pytest.raises(Exception):
            LeadUpdate(notes="bad\x00note")

    def test_rejects_invalid_status(self):
        from app.schemas.lead import LeadUpdate
        with pytest.raises(Exception):
            LeadUpdate(qualification_status="maybe")

    def test_valid_partial_update(self):
        from app.schemas.lead import LeadUpdate
        update = LeadUpdate(notes="  follow up call  ")
        assert update.notes == "follow up call"  # stripped by validate_safe_string


# ---------------------------------------------------------------------------
# Pydantic schema validation — HumanMessageCreate (conversation.py)
# ---------------------------------------------------------------------------


class TestHumanMessageCreateValidation:
    def test_rejects_null_byte_in_content(self):
        from app.schemas.conversation import HumanMessageCreate
        with pytest.raises(Exception):
            HumanMessageCreate(content="hello\x00world")

    def test_rejects_whitespace_only_content(self):
        from app.schemas.conversation import HumanMessageCreate
        with pytest.raises(Exception):
            HumanMessageCreate(content="   ")

    def test_valid_content(self):
        from app.schemas.conversation import HumanMessageCreate
        msg = HumanMessageCreate(content="  Hello there  ")
        # validate_safe_string strips whitespace
        assert msg.content == "Hello there"

    def test_rejects_oversized_content(self):
        from app.schemas.conversation import HumanMessageCreate
        with pytest.raises(Exception):
            HumanMessageCreate(content="x" * 4097)


# ---------------------------------------------------------------------------
# Pydantic schema validation — UserCreate (auth.py)
# ---------------------------------------------------------------------------


class TestUserCreateValidation:
    def test_rejects_null_byte_in_business_name(self):
        from app.schemas.auth import UserCreate
        with pytest.raises(Exception):
            UserCreate(
                business_name="Biz\x00Name",
                email="test@example.com",
                password="Password1",
                full_name="Test User",
            )

    def test_rejects_null_byte_in_full_name(self):
        from app.schemas.auth import UserCreate
        with pytest.raises(Exception):
            UserCreate(
                business_name="Biz",
                email="test@example.com",
                password="Password1",
                full_name="Test\x00User",
            )

    def test_valid_user_create(self):
        from app.schemas.auth import UserCreate
        user = UserCreate(
            business_name="  My Biz  ",
            email="owner@example.com",
            password="SecurePass1",
            full_name="  John Doe  ",
        )
        assert user.business_name == "My Biz"
        assert user.full_name == "John Doe"


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------


class TestRateLimitingSetup:
    """Verify limiter is correctly constructed."""

    def test_limiter_is_created(self):
        from app.core.rate_limiting import limiter
        assert limiter is not None

    def test_tenant_rate_limit_string(self):
        from app.core.rate_limiting import TENANT_RATE_LIMIT
        assert "minute" in TENANT_RATE_LIMIT

    def test_get_ip_key_returns_string(self):
        from app.core.rate_limiting import _get_ip_key
        mock_request = MagicMock(spec=Request)
        mock_request.headers = {}
        mock_request.client = MagicMock()
        mock_request.client.host = "1.2.3.4"
        # get_remote_address uses request.client.host
        result = _get_ip_key(mock_request)
        assert isinstance(result, str)

    def test_get_tenant_key_with_no_auth_falls_back_to_ip(self):
        from app.core.rate_limiting import _get_tenant_key
        mock_request = MagicMock(spec=Request)
        mock_request.headers = {"Authorization": ""}
        mock_request.client = MagicMock()
        mock_request.client.host = "5.6.7.8"
        key = _get_tenant_key(mock_request)
        assert key.startswith("ip:")

    def test_extract_tenant_id_invalid_token(self):
        from app.core.rate_limiting import _extract_tenant_id_from_jwt
        assert _extract_tenant_id_from_jwt("not.a.jwt.at.all") is None

    def test_extract_tenant_id_from_valid_jwt(self):
        """Build a real JWT and verify tenant_id extraction."""
        from app.core.security import create_access_token
        from app.core.rate_limiting import _extract_tenant_id_from_jwt
        import uuid
        tenant_id = str(uuid.uuid4())
        token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            email="test@test.com",
        )
        extracted = _extract_tenant_id_from_jwt(token)
        assert extracted == tenant_id


class TestRateLimitEnforcement:
    """Verify that 429 is returned after limit is exceeded using TestClient."""

    def _make_limited_app(self, limit: str = "3/minute"):
        """Create a minimal FastAPI app with rate limiting enabled."""
        from app.core.rate_limiting import limiter, rate_limit_exceeded_handler
        from slowapi.errors import RateLimitExceeded
        from slowapi import _rate_limit_exceeded_handler

        app = FastAPI()
        app.state.limiter = limiter
        app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

        @app.get("/limited")
        @limiter.limit(limit)
        async def limited_route(request: Request):
            return {"ok": True}

        return app

    def test_within_limit_returns_200(self):
        """Requests within the limit should succeed."""
        # Use a high limit so this test always passes
        app = self._make_limited_app("1000/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/limited")
            assert response.status_code == 200

    def test_exceeding_limit_returns_429(self):
        """After exceeding the per-route limit a 429 should be returned."""
        app = self._make_limited_app("2/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            # First two requests should succeed
            r1 = client.get("/limited")
            r2 = client.get("/limited")
            # Third request should be rate-limited
            r3 = client.get("/limited")

            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r3.status_code == 429

    def test_429_response_has_correct_structure(self):
        """The 429 body should follow the platform error envelope."""
        app = self._make_limited_app("1/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            client.get("/limited")      # consume limit
            response = client.get("/limited")  # trigger 429

        assert response.status_code == 429
        body = response.json()
        assert body["error_code"] == "rate_limit_exceeded"
        assert body["status_code"] == 429
        assert "message" in body

    def test_429_response_includes_retry_after_header(self):
        """The 429 response should include a Retry-After header."""
        app = self._make_limited_app("1/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            client.get("/limited")
            response = client.get("/limited")

        assert "retry-after" in response.headers


# ---------------------------------------------------------------------------
# Security headers middleware
# ---------------------------------------------------------------------------


class TestSecurityHeadersMiddleware:
    """Verify XSS and security headers are injected on every response."""

    def _make_app_with_middleware(self):
        from app.middleware.security_headers_middleware import SecurityHeadersMiddleware

        app = FastAPI()
        app.add_middleware(SecurityHeadersMiddleware)

        @app.get("/test")
        async def test_route():
            return {"ok": True}

        @app.get("/error")
        async def error_route():
            from fastapi import HTTPException
            raise HTTPException(status_code=400, detail="bad request")

        return app

    def test_x_content_type_options_header(self):
        app = self._make_app_with_middleware()
        with TestClient(app) as client:
            response = client.get("/test")
        assert response.headers.get("x-content-type-options") == "nosniff"

    def test_x_xss_protection_header(self):
        app = self._make_app_with_middleware()
        with TestClient(app) as client:
            response = client.get("/test")
        assert response.headers.get("x-xss-protection") == "1; mode=block"

    def test_x_frame_options_header(self):
        app = self._make_app_with_middleware()
        with TestClient(app) as client:
            response = client.get("/test")
        assert response.headers.get("x-frame-options") == "DENY"

    def test_referrer_policy_header(self):
        app = self._make_app_with_middleware()
        with TestClient(app) as client:
            response = client.get("/test")
        assert response.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    def test_csp_header_present(self):
        app = self._make_app_with_middleware()
        with TestClient(app) as client:
            response = client.get("/test")
        assert "content-security-policy" in response.headers

    def test_permissions_policy_header(self):
        app = self._make_app_with_middleware()
        with TestClient(app) as client:
            response = client.get("/test")
        assert "permissions-policy" in response.headers

    def test_headers_present_on_error_responses(self):
        """Security headers should also appear on error responses."""
        app = self._make_app_with_middleware()
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/error")
        assert response.headers.get("x-content-type-options") == "nosniff"
        assert response.headers.get("x-frame-options") == "DENY"
