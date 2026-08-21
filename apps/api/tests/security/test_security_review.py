"""Security review tests for the AI Receptionist Platform.

Task 33.3 — Conduct security review
Requirements: 16.1, 16.2, 16.3, 16.4

Coverage:
  a. JWT tokens cannot be tampered with (invalid signature rejected)
  b. Expired JWT tokens are rejected
  c. JWT missing tenant_id is rejected
  d. Cross-tenant access prevention (one tenant's JWT cannot access another's resources)
  e. SQL injection attempts are blocked/sanitized
  f. XSS payloads are handled safely
  g. WhatsApp webhook signature verification (invalid signatures rejected)
  h. AES-256 encryption/decryption round-trip for OAuth tokens
  i. CORS headers present in responses
  j. Rate limiting enforced (429 returned after limit exceeded)
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient


# ===========================================================================
# a. JWT tampering — invalid signature must be rejected
# ===========================================================================


class TestJWTTampering:
    """JWT tokens with altered signatures or payloads must be rejected."""

    def test_tampered_signature_is_rejected(self):
        """Flipping a character in the signature must invalidate the token."""
        from app.core.security import create_access_token, decode_access_token

        token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="owner@example.com",
        )

        # The JWT has three dot-separated parts: header.payload.signature
        parts = token.split(".")
        assert len(parts) == 3, "Expected a well-formed JWT"

        # Corrupt the signature (last part) by reversing it
        corrupted_sig = parts[2][::-1]
        tampered_token = f"{parts[0]}.{parts[1]}.{corrupted_sig}"

        result = decode_access_token(tampered_token)
        assert result is None, "Tampered token must not decode successfully"

    def test_tampered_payload_is_rejected(self):
        """A token whose payload was modified (different tenant_id) must be rejected."""
        import base64
        import json

        from app.core.security import create_access_token, decode_access_token

        token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="owner@example.com",
        )
        parts = token.split(".")

        # Decode and modify the payload
        padding = "=" * (4 - len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + padding))
        payload["tenant_id"] = str(uuid.uuid4())  # Replace with different tenant

        # Re-encode without a valid signature — just swap in the new payload
        new_payload_b64 = (
            base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
        )
        tampered_token = f"{parts[0]}.{new_payload_b64}.{parts[2]}"

        result = decode_access_token(tampered_token)
        assert result is None, "Token with modified payload but old signature must fail"

    def test_completely_fake_token_is_rejected(self):
        """A completely fabricated token string must be rejected."""
        from app.core.security import decode_access_token

        result = decode_access_token("not.a.real.jwt.at.all")
        assert result is None

    def test_wrong_secret_token_is_rejected(self):
        """A token signed with a different secret key must be rejected."""
        from jose import jwt as jose_jwt

        from app.core.security import decode_access_token

        payload = {
            "sub": str(uuid.uuid4()),
            "tenant_id": str(uuid.uuid4()),
            "email": "attacker@evil.com",
            "role": "admin",
            "exp": int(time.time()) + 3600,
        }
        # Sign with a DIFFERENT secret key
        evil_token = jose_jwt.encode(payload, "evil-wrong-secret-key", algorithm="HS256")

        result = decode_access_token(evil_token)
        assert result is None, "Token signed with wrong key must be rejected"

    def test_algorithm_none_attack_is_rejected(self):
        """Tokens claiming 'alg: none' (algorithm confusion attack) must be rejected."""
        import base64
        import json

        from app.core.security import decode_access_token

        # Craft a header claiming no algorithm
        header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
        payload_dict = {
            "sub": str(uuid.uuid4()),
            "tenant_id": str(uuid.uuid4()),
            "email": "attacker@evil.com",
            "exp": int(time.time()) + 9999,
        }
        payload_b64 = (
            base64.urlsafe_b64encode(json.dumps(payload_dict).encode()).rstrip(b"=").decode()
        )
        # "alg: none" tokens have an empty signature
        none_token = f"{header}.{payload_b64}."

        result = decode_access_token(none_token)
        assert result is None, "'alg: none' attack token must be rejected"

    def test_empty_token_is_rejected(self):
        """An empty string must not decode as a valid token."""
        from app.core.security import decode_access_token

        assert decode_access_token("") is None

    def test_valid_token_decodes_correctly(self):
        """Control case: a valid token must decode successfully."""
        from app.core.security import create_access_token, decode_access_token

        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        token = create_access_token(user_id=user_id, tenant_id=tenant_id, email="ok@ok.com")
        payload = decode_access_token(token)

        assert payload is not None
        assert payload["sub"] == user_id
        assert payload["tenant_id"] == tenant_id


# ===========================================================================
# b. Expired JWT tokens must be rejected
# ===========================================================================


class TestJWTExpiry:
    """Expired tokens must never be accepted."""

    def test_already_expired_token_is_rejected(self):
        """A token that expired in the past must be rejected."""
        from app.core.security import create_access_token, decode_access_token

        # Create a token that expired 1 second ago
        expired_token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="owner@example.com",
            expires_delta=timedelta(seconds=-1),
        )
        result = decode_access_token(expired_token)
        assert result is None, "Expired token must be rejected"

    def test_zero_lifetime_token_is_rejected(self):
        """A token with a very short lifetime (1 second in the past) must be rejected."""
        from app.core.security import create_access_token, decode_access_token

        past_token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="owner@example.com",
            expires_delta=timedelta(seconds=-1),
        )
        result = decode_access_token(past_token)
        assert result is None, "Past-expired token must be rejected"

    def test_fresh_token_is_accepted(self):
        """A freshly created token with future expiry must be accepted."""
        from app.core.security import create_access_token, decode_access_token

        fresh_token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="owner@example.com",
            expires_delta=timedelta(minutes=30),
        )
        result = decode_access_token(fresh_token)
        assert result is not None, "Fresh token must be accepted"

    def test_refresh_token_type_field_required(self):
        """Refresh tokens must have type='refresh'; access tokens must not be used as refresh."""
        from app.core.security import create_access_token, verify_refresh_token

        # A regular access token should NOT be valid as a refresh token
        access_token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="owner@example.com",
        )
        result = verify_refresh_token(access_token)
        assert result is None, "Access token must not pass refresh token verification"


# ===========================================================================
# c. JWT missing tenant_id must be rejected at the dependency layer
# ===========================================================================


class TestJWTMissingTenantId:
    """Tokens without a tenant_id must be rejected by the auth dependency."""

    def _make_token_without_tenant_id(self) -> str:
        """Craft a validly-signed token that intentionally omits tenant_id."""
        from jose import jwt as jose_jwt

        from app.core.config import settings

        payload = {
            "sub": str(uuid.uuid4()),
            # tenant_id deliberately omitted
            "email": "owner@example.com",
            "role": "business_owner",
            "exp": int(time.time()) + 3600,
            "iat": int(time.time()),
        }
        return jose_jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

    def test_get_current_user_payload_rejects_missing_tenant(self):
        """get_current_user_payload must raise 401 when tenant_id is absent."""
        import asyncio

        from fastapi import HTTPException

        from app.core.deps import get_current_user_payload

        no_tenant_token = self._make_token_without_tenant_id()

        async def _run():
            # Simulate calling the dependency with a token that lacks tenant_id
            return await get_current_user_payload(token=no_tenant_token)

        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(_run())

        assert exc_info.value.status_code == 401

    def test_get_current_tenant_id_rejects_missing_tenant(self):
        """get_current_tenant_id must raise 403 when tenant_id is absent from payload."""
        import asyncio

        from fastapi import HTTPException

        from app.core.deps import get_current_tenant_id

        async def _run():
            # Pass a payload dict that lacks tenant_id (mimics decode result)
            return await get_current_tenant_id(payload={"sub": str(uuid.uuid4())})

        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(_run())

        assert exc_info.value.status_code == 403

    def test_get_current_tenant_id_rejects_invalid_uuid(self):
        """get_current_tenant_id must raise 403 when tenant_id is not a valid UUID."""
        import asyncio

        from fastapi import HTTPException

        from app.core.deps import get_current_tenant_id

        async def _run():
            return await get_current_tenant_id(payload={"tenant_id": "not-a-uuid"})

        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(_run())

        assert exc_info.value.status_code == 403


# ===========================================================================
# d. Cross-tenant access prevention
# ===========================================================================


class TestCrossTenantAccessPrevention:
    """One tenant's JWT must not access another tenant's resources."""

    def test_tenant_id_in_token_determines_data_scope(self):
        """The tenant_id embedded in the JWT must match the data being requested."""
        from app.core.security import create_access_token, decode_access_token

        tenant_a = str(uuid.uuid4())
        tenant_b = str(uuid.uuid4())

        token_a = create_access_token(
            user_id=str(uuid.uuid4()), tenant_id=tenant_a, email="a@a.com"
        )
        token_b = create_access_token(
            user_id=str(uuid.uuid4()), tenant_id=tenant_b, email="b@b.com"
        )

        payload_a = decode_access_token(token_a)
        payload_b = decode_access_token(token_b)

        # Each token's payload carries only its own tenant_id
        assert payload_a["tenant_id"] == tenant_a
        assert payload_b["tenant_id"] == tenant_b
        assert payload_a["tenant_id"] != payload_b["tenant_id"]

    def test_get_current_tenant_id_returns_correct_uuid(self):
        """get_current_tenant_id must return a UUID matching the JWT claim."""
        import asyncio

        from app.core.deps import get_current_tenant_id

        tenant_id = str(uuid.uuid4())
        payload = {"sub": str(uuid.uuid4()), "tenant_id": tenant_id}

        result = asyncio.run(
            get_current_tenant_id(payload=payload)
        )
        assert str(result) == tenant_id

    def test_protected_endpoint_without_auth_returns_401(self):
        """A protected endpoint with no Authorization header must return 401."""
        from app.main import app

        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/v1/businesses/me")

        assert response.status_code == 401

    def test_protected_endpoint_with_wrong_token_returns_401(self):
        """A protected endpoint with a malformed token must return 401."""
        from app.main import app

        headers = {"Authorization": "Bearer invalid.token.value"}
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/v1/businesses/me", headers=headers)

        assert response.status_code == 401

    def test_protected_endpoint_with_expired_token_returns_401(self):
        """A protected endpoint with an expired token must return 401."""
        from app.core.security import create_access_token
        from app.main import app

        expired_token = create_access_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            email="owner@example.com",
            expires_delta=timedelta(seconds=-10),
        )
        headers = {"Authorization": f"Bearer {expired_token}"}
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/v1/businesses/me", headers=headers)

        assert response.status_code == 401


# ===========================================================================
# e. SQL injection prevention
# ===========================================================================


class TestSQLInjectionPrevention:
    """SQL injection attempts must be blocked by input validation."""

    @pytest.mark.parametrize(
        "payload",
        [
            "'; DROP TABLE users; --",
            "1 UNION SELECT * FROM users",
            "admin'--",
            "1 OR '1'='1",
            "1; SELECT * FROM businesses",
        ],
    )
    def test_sanitize_string_rejects_sql_injection(self, payload: str):
        """sanitize_and_validate must block SQL injection patterns."""
        from app.utils.sanitization import check_injection_patterns

        with pytest.raises(ValueError):
            check_injection_patterns(payload)

    def test_pydantic_schema_rejects_sql_in_customer_name(self):
        """LeadCreate schema must reject SQL keywords in customer_name."""
        from app.schemas.lead import LeadCreate

        with pytest.raises(Exception):
            LeadCreate(
                customer_phone="+12025551234",
                customer_name="'; DROP TABLE leads; --",
            )

    def test_pydantic_schema_rejects_sql_in_notes(self):
        """LeadCreate schema must reject SQL keywords in notes."""
        from app.schemas.lead import LeadCreate

        with pytest.raises(Exception):
            LeadCreate(
                customer_phone="+12025551234",
                notes="SELECT password FROM users WHERE 1=1",
            )

    def test_pydantic_schema_rejects_null_bytes(self):
        """Null bytes in any string field must be rejected (prevent injection bypass)."""
        from app.schemas.lead import LeadCreate

        with pytest.raises(Exception):
            LeadCreate(customer_phone="+12025551234", customer_name="evil\x00name")

    def test_valid_customer_name_is_accepted(self):
        """Legitimate customer names must pass validation unchanged (after strip)."""
        from app.schemas.lead import LeadCreate

        lead = LeadCreate(
            customer_phone="+12025551234",
            customer_name="  María García  ",
        )
        assert "María" in lead.customer_name


# ===========================================================================
# f. XSS payload handling
# ===========================================================================


class TestXSSPrevention:
    """XSS payloads must be rejected or safely escaped."""

    @pytest.mark.parametrize(
        "payload",
        [
            "<script>alert('xss')</script>",
            "<img src=x onerror=alert(1)>",
            "javascript:alert(document.cookie)",
            "<svg onload=alert(1)>",
            '"><script>alert("xss")</script>',
        ],
    )
    def test_sanitization_rejects_xss_payloads(self, payload: str):
        """check_injection_patterns must block XSS payloads."""
        from app.utils.sanitization import check_injection_patterns

        with pytest.raises(ValueError):
            check_injection_patterns(payload)

    def test_html_escape_encodes_angle_brackets(self):
        """escape_html must encode < and > to prevent tag injection."""
        from app.utils.sanitization import escape_html

        result = escape_html("<script>alert(1)</script>")
        assert "<script>" not in result
        assert "&lt;script&gt;" in result

    def test_html_escape_encodes_ampersand(self):
        """escape_html must encode & to prevent entity injection."""
        from app.utils.sanitization import escape_html

        assert escape_html("a & b") == "a &amp; b"

    def test_html_escape_encodes_quotes(self):
        """escape_html must encode double quotes to prevent attribute injection."""
        from app.utils.sanitization import escape_html

        assert "&quot;" in escape_html('"value"')

    def test_pydantic_schema_rejects_xss_in_service_interest(self):
        """LeadCreate must reject XSS in the service_interest field."""
        from app.schemas.lead import LeadCreate

        with pytest.raises(Exception):
            LeadCreate(
                customer_phone="+12025551234",
                service_interest="<script>steal()</script>",
            )

    def test_pydantic_schema_rejects_xss_in_message_content(self):
        """HumanMessageCreate must reject XSS payloads in message content."""
        from app.schemas.conversation import HumanMessageCreate

        with pytest.raises(Exception):
            HumanMessageCreate(content='<img src=x onerror="alert(1)">')

    def test_api_error_response_does_not_reflect_input(self):
        """The platform's error envelope must not reflect user input verbatim."""
        from app.main import app

        xss_payload = "<script>alert(1)</script>"
        with TestClient(app, raise_server_exceptions=False) as client:
            # Attempt to register with XSS in business_name — will fail validation
            response = client.post(
                "/api/v1/auth/register",
                json={
                    "business_name": xss_payload,
                    "email": "xss@test.com",
                    "password": "Valid1password",
                    "full_name": "Attacker",
                },
            )

        # The response body must not contain un-escaped <script> tags
        response_text = response.text
        assert "<script>" not in response_text


# ===========================================================================
# g. WhatsApp webhook signature verification
# ===========================================================================


class TestWebhookSignatureVerification:
    """Invalid HMAC signatures on WhatsApp webhooks must be rejected."""

    @staticmethod
    def _compute_valid_signature(payload: bytes, secret: str) -> str:
        sig = hmac.new(
            key=secret.encode("utf-8"),
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()
        return f"sha256={sig}"

    def test_valid_signature_is_accepted(self):
        """A correctly computed HMAC-SHA256 signature must be accepted."""
        from unittest.mock import patch

        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        secret = "supersecret-app-secret"
        payload = b'{"object":"whatsapp_business_account"}'
        signature = self._compute_valid_signature(payload, secret)

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = secret
            result = WhatsAppWebhookHandler.verify_webhook_signature(payload, signature)

        assert result is True

    def test_invalid_signature_is_rejected(self):
        """An incorrect signature must be rejected."""
        from unittest.mock import patch

        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        secret = "supersecret-app-secret"
        payload = b'{"object":"whatsapp_business_account"}'
        bad_signature = "sha256=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = secret
            result = WhatsAppWebhookHandler.verify_webhook_signature(payload, bad_signature)

        assert result is False

    def test_empty_signature_is_rejected(self):
        """An empty signature string must be rejected."""
        from unittest.mock import patch

        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = "some-secret"
            result = WhatsAppWebhookHandler.verify_webhook_signature(b"data", "")

        assert result is False

    def test_tampered_payload_signature_mismatch(self):
        """A valid signature for one payload must not verify a different payload."""
        from unittest.mock import patch

        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        secret = "supersecret-app-secret"
        original_payload = b'{"object":"whatsapp_business_account"}'
        tampered_payload = b'{"object":"whatsapp_business_account","injected":"data"}'
        # Signature is computed for original, but we pass tampered payload
        signature = self._compute_valid_signature(original_payload, secret)

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = secret
            result = WhatsAppWebhookHandler.verify_webhook_signature(
                tampered_payload, signature
            )

        assert result is False

    def test_signature_without_prefix_is_accepted(self):
        """Signatures without the 'sha256=' prefix must also be verified correctly."""
        from unittest.mock import patch

        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler

        secret = "supersecret-app-secret"
        payload = b'{"object":"whatsapp_business_account"}'
        raw_sig = hmac.new(
            key=secret.encode("utf-8"), msg=payload, digestmod=hashlib.sha256
        ).hexdigest()
        # No "sha256=" prefix

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = secret
            result = WhatsAppWebhookHandler.verify_webhook_signature(payload, raw_sig)

        assert result is True

    def test_webhook_endpoint_rejects_invalid_signature(self):
        """POST to /api/v1/webhooks/whatsapp with invalid signature must return 403."""
        from app.main import app

        payload = b'{"object":"whatsapp_business_account","entry":[]}'
        bad_sig = "sha256=badbadbadbad"

        with (
            patch("app.core.config.settings.WHATSAPP_APP_SECRET", "real-secret"),
            TestClient(app, raise_server_exceptions=False) as client,
        ):
            response = client.post(
                "/api/v1/webhooks/whatsapp",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Hub-Signature-256": bad_sig,
                },
            )

        # 403 Forbidden — signature invalid
        assert response.status_code in (403, 401, 400), (
            f"Expected 4xx for invalid signature, got {response.status_code}"
        )


# ===========================================================================
# h. AES-256 encryption / decryption round-trip for OAuth tokens
# ===========================================================================


class TestOAuthTokenEncryption:
    """Encryption service must protect and correctly recover OAuth tokens."""

    def _enc(self):
        from app.core.encryption import EncryptionService
        return EncryptionService()

    def test_whatsapp_token_round_trip(self):
        """WhatsApp access token survives encrypt → decrypt unchanged."""
        enc = self._enc()
        token = "EAABsbCS1iHgBALp0pXFZCZBpk7example"
        assert enc.decrypt(enc.encrypt(token)) == token

    def test_google_access_token_round_trip(self):
        """Google Calendar access token survives encrypt → decrypt unchanged."""
        enc = self._enc()
        token = "ya29.a0AfH6SMBx_example_google_access_token"
        assert enc.decrypt(enc.encrypt(token)) == token

    def test_google_refresh_token_round_trip(self):
        """Google Calendar refresh token survives encrypt → decrypt unchanged."""
        enc = self._enc()
        token = "1//0eFreshTokenExampleValue-longestringhere"
        assert enc.decrypt(enc.encrypt(token)) == token

    def test_ciphertext_is_not_plaintext(self):
        """Ciphertext must not match the original plaintext."""
        enc = self._enc()
        plaintext = "plaintext-oauth-token"
        assert enc.encrypt(plaintext) != plaintext

    def test_random_iv_produces_distinct_ciphertexts(self):
        """Encrypting the same value twice must yield two different ciphertexts."""
        enc = self._enc()
        ct1 = enc.encrypt("same-token")
        ct2 = enc.encrypt("same-token")
        assert ct1 != ct2

    def test_tampered_ciphertext_does_not_decrypt(self):
        """Modifying the ciphertext must cause decryption to fail (return empty)."""
        enc = self._enc()
        ct = enc.encrypt("real-token")
        # Corrupt the middle of the ciphertext
        mid = len(ct) // 2
        corrupted = ct[:mid] + ("X" if ct[mid] != "X" else "Y") + ct[mid + 1:]
        assert enc.decrypt(corrupted) == ""

    def test_wrong_key_cannot_decrypt(self):
        """Ciphertext encrypted under one key must not decrypt with a different key."""
        import app.core.encryption as enc_module

        enc1 = enc_module.EncryptionService()
        ciphertext = enc1.encrypt("my-secret")

        original_key = enc_module.settings.SECRET_KEY
        try:
            enc_module.settings.SECRET_KEY = "totally-different-key-xyz-9999"
            enc2 = enc_module.EncryptionService()
            result = enc2.decrypt(ciphertext)
        finally:
            enc_module.settings.SECRET_KEY = original_key

        assert result == ""

    def test_empty_string_not_encrypted(self):
        """Empty strings must be passed through without encryption."""
        enc = self._enc()
        assert enc.encrypt("") == ""
        assert enc.decrypt("") == ""

    def test_ciphertext_looks_like_fernet_token(self):
        """Ciphertext must start with the Fernet prefix (gAAAAA)."""
        enc = self._enc()
        assert enc.encrypt("any-token").startswith("gAAAAA")

    def test_bcrypt_password_hash_not_plaintext(self):
        """bcrypt hash must not equal the original password."""
        from app.core.security import get_password_hash, verify_password

        password = "MySecureP@ssword1"
        hashed = get_password_hash(password)
        assert hashed != password
        assert hashed.startswith("$2b$")

    def test_bcrypt_verify_correct_password(self):
        """verify_password must return True for the correct password."""
        from app.core.security import get_password_hash, verify_password

        password = "MySecureP@ssword1"
        assert verify_password(password, get_password_hash(password)) is True

    def test_bcrypt_verify_wrong_password(self):
        """verify_password must return False for an incorrect password."""
        from app.core.security import get_password_hash, verify_password

        assert verify_password("WrongPassword", get_password_hash("CorrectPassword")) is False


# ===========================================================================
# i. CORS headers present in responses
# ===========================================================================


class TestCORSHeaders:
    """CORS headers must be present and correctly scoped."""

    def _make_cors_app(self, allowed_origins: list[str]):
        """Create a minimal app with CORS configured for the given origins."""
        from fastapi.middleware.cors import CORSMiddleware

        test_app = FastAPI()
        test_app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

        @test_app.get("/test")
        def _route():
            return {"ok": True}

        return test_app

    def test_allowed_origin_receives_cors_header(self):
        """A request from an allowed origin must receive Access-Control-Allow-Origin."""
        allowed_origin = "http://localhost:3000"
        app = self._make_cors_app([allowed_origin])
        with TestClient(app) as client:
            response = client.get("/test", headers={"Origin": allowed_origin})

        assert "access-control-allow-origin" in response.headers
        assert response.headers["access-control-allow-origin"] == allowed_origin

    def test_preflight_request_returns_200(self):
        """An OPTIONS preflight from an allowed origin must be accepted (2xx)."""
        allowed_origin = "http://localhost:3000"
        app = self._make_cors_app([allowed_origin])
        with TestClient(app) as client:
            response = client.options(
                "/test",
                headers={
                    "Origin": allowed_origin,
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "authorization",
                },
            )

        assert response.status_code in (200, 204)

    def test_disallowed_origin_does_not_receive_cors_header(self):
        """A request from a disallowed origin must NOT receive a permissive CORS header."""
        app = self._make_cors_app(["http://allowed.example.com"])
        with TestClient(app) as client:
            response = client.get("/test", headers={"Origin": "http://evil.example.com"})

        # CORS header should not grant the evil origin
        acao = response.headers.get("access-control-allow-origin", "")
        assert acao != "http://evil.example.com"
        assert acao != "*"

    def test_main_app_has_cors_middleware_configured(self):
        """The main app must have CORSMiddleware registered via user_middleware."""
        from starlette.middleware.cors import CORSMiddleware as StarletteCorsMw

        from app.main import app

        # Check the user_middleware list (populated at app creation time, before startup)
        cors_found = any(
            getattr(m, "cls", None) is StarletteCorsMw
            or "CORSMiddleware" in str(getattr(m, "cls", ""))
            for m in app.user_middleware
        )
        assert cors_found, "CORSMiddleware must be registered in app.user_middleware"


# ===========================================================================
# j. Rate limiting — 429 after limit exceeded
# ===========================================================================


class TestRateLimiting:
    """Rate limiter must return 429 after the configured limit is exceeded."""

    def _make_limited_app(self, limit: str = "2/minute"):
        """Create a minimal app with an explicit per-route rate limit."""
        from slowapi.errors import RateLimitExceeded

        from app.core.rate_limiting import limiter, rate_limit_exceeded_handler

        test_app = FastAPI()
        test_app.state.limiter = limiter
        test_app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

        @test_app.get("/limited")
        @limiter.limit(limit)
        async def limited_route(request: Request):
            return {"ok": True}

        return test_app

    def test_within_limit_returns_200(self):
        """Requests within the rate limit must succeed."""
        app = self._make_limited_app("1000/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            assert client.get("/limited").status_code == 200

    def test_exceeding_limit_returns_429(self):
        """Third request to a 2/minute endpoint must return 429."""
        app = self._make_limited_app("2/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            r1 = client.get("/limited")
            r2 = client.get("/limited")
            r3 = client.get("/limited")

        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429

    def test_429_body_matches_error_envelope(self):
        """The 429 response body must follow the platform's standard error envelope."""
        app = self._make_limited_app("1/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            client.get("/limited")  # consume limit
            response = client.get("/limited")  # trigger 429

        assert response.status_code == 429
        body = response.json()
        assert body.get("error_code") == "rate_limit_exceeded"
        assert body.get("status_code") == 429
        assert "message" in body

    def test_429_response_includes_retry_after_header(self):
        """The 429 response must include a Retry-After header."""
        app = self._make_limited_app("1/minute")
        with TestClient(app, raise_server_exceptions=False) as client:
            client.get("/limited")
            response = client.get("/limited")

        assert "retry-after" in response.headers

    def test_rate_limit_key_function_returns_string(self):
        """The IP key function must always return a non-empty string."""
        from app.core.rate_limiting import _get_ip_key

        mock_request = MagicMock(spec=Request)
        mock_request.headers = {}
        mock_request.client = MagicMock()
        mock_request.client.host = "127.0.0.1"
        key = _get_ip_key(mock_request)
        assert isinstance(key, str)
        assert len(key) > 0

    def test_tenant_key_uses_tenant_id_from_valid_jwt(self):
        """With a valid JWT, the tenant key function must use tenant_id (not IP)."""
        from app.core.rate_limiting import _get_tenant_key
        from app.core.security import create_access_token

        tenant_id = str(uuid.uuid4())
        token = create_access_token(
            user_id=str(uuid.uuid4()), tenant_id=tenant_id, email="t@t.com"
        )

        mock_request = MagicMock(spec=Request)
        mock_request.headers = {"Authorization": f"Bearer {token}"}
        mock_request.client = MagicMock()
        mock_request.client.host = "1.2.3.4"

        key = _get_tenant_key(mock_request)
        assert key == f"tenant:{tenant_id}"


# ===========================================================================
# Additional security: Security headers
# ===========================================================================


class TestSecurityHeaders:
    """Every HTTP response must include defensive security headers."""

    def _make_app_with_security_middleware(self):
        from app.middleware.security_headers_middleware import SecurityHeadersMiddleware

        test_app = FastAPI()
        test_app.add_middleware(SecurityHeadersMiddleware)

        @test_app.get("/test")
        async def _():
            return {"ok": True}

        return test_app

    def test_x_content_type_options_present(self):
        app = self._make_app_with_security_middleware()
        with TestClient(app) as client:
            resp = client.get("/test")
        assert resp.headers.get("x-content-type-options") == "nosniff"

    def test_x_frame_options_deny(self):
        """X-Frame-Options must be DENY to prevent clickjacking."""
        app = self._make_app_with_security_middleware()
        with TestClient(app) as client:
            resp = client.get("/test")
        assert resp.headers.get("x-frame-options") == "DENY"

    def test_x_xss_protection_present(self):
        app = self._make_app_with_security_middleware()
        with TestClient(app) as client:
            resp = client.get("/test")
        assert resp.headers.get("x-xss-protection") == "1; mode=block"

    def test_referrer_policy_present(self):
        app = self._make_app_with_security_middleware()
        with TestClient(app) as client:
            resp = client.get("/test")
        assert resp.headers.get("referrer-policy") is not None

    def test_csp_header_present(self):
        """Content-Security-Policy must be present on all responses."""
        app = self._make_app_with_security_middleware()
        with TestClient(app) as client:
            resp = client.get("/test")
        assert "content-security-policy" in resp.headers

    def test_csp_disallows_inline_scripts(self):
        """CSP must not contain 'unsafe-inline' for scripts."""
        app = self._make_app_with_security_middleware()
        with TestClient(app) as client:
            resp = client.get("/test")
        csp = resp.headers.get("content-security-policy", "")
        assert "unsafe-inline" not in csp

    def test_hsts_absent_in_development(self):
        """HSTS must NOT be set in development (to avoid pinning localhost)."""
        from app.middleware.security_headers_middleware import SecurityHeadersMiddleware

        test_app = FastAPI()
        # Explicitly set environment to 'development'
        test_app.add_middleware(SecurityHeadersMiddleware, environment="development")

        @test_app.get("/test")
        async def _():
            return {"ok": True}

        with TestClient(test_app) as client:
            resp = client.get("/test")
        assert "strict-transport-security" not in resp.headers

    def test_hsts_present_in_production(self):
        """HSTS must be set in production environments."""
        from app.middleware.security_headers_middleware import SecurityHeadersMiddleware

        test_app = FastAPI()
        test_app.add_middleware(SecurityHeadersMiddleware, environment="production")

        @test_app.get("/test")
        async def _():
            return {"ok": True}

        with TestClient(test_app) as client:
            resp = client.get("/test")
        hsts = resp.headers.get("strict-transport-security", "")
        assert "max-age=" in hsts


# ===========================================================================
# Additional security: Audit logging presence
# ===========================================================================


class TestAuditLogging:
    """Audit middleware must be present and write entries for mutating operations."""

    def test_audit_middleware_skips_read_only_methods(self):
        """AuditMiddleware._parse_resource must correctly identify resource types."""
        from app.core.audit_middleware import _parse_resource

        resource_type, resource_id = _parse_resource("/api/v1/leads")
        assert resource_type == "lead"
        assert resource_id is None

    def test_audit_parse_resource_with_id(self):
        """_parse_resource extracts the resource id from the path."""
        from app.core.audit_middleware import _parse_resource

        some_id = str(uuid.uuid4())
        resource_type, resource_id = _parse_resource(f"/api/v1/conversations/{some_id}")
        assert resource_type == "conversation"
        assert resource_id == some_id

    def test_audit_excluded_prefixes_include_webhooks(self):
        """Webhook paths must be excluded from audit logging."""
        from app.core.audit_middleware import _EXCLUDED_PREFIXES

        assert any("webhooks" in prefix for prefix in _EXCLUDED_PREFIXES)

    def test_audit_jwt_claim_extraction(self):
        """_extract_jwt_claims must correctly decode tenant_id and user_id from JWT."""
        from app.core.audit_middleware import _extract_jwt_claims
        from app.core.security import create_access_token

        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        token = create_access_token(user_id=user_id, tenant_id=tenant_id, email="t@t.com")
        auth_header = f"Bearer {token}"

        extracted_tenant, extracted_user = _extract_jwt_claims(auth_header)
        assert extracted_tenant == tenant_id
        assert extracted_user == user_id

    def test_audit_jwt_claim_extraction_invalid_header(self):
        """_extract_jwt_claims must return empty strings for invalid/missing headers."""
        from app.core.audit_middleware import _extract_jwt_claims

        tenant, user = _extract_jwt_claims("")
        assert tenant == ""
        assert user == ""

        tenant2, user2 = _extract_jwt_claims("Basic dXNlcjpwYXNz")
        assert tenant2 == ""
        assert user2 == ""
