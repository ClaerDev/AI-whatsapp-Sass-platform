"""Unit tests for the EncryptionService and HTTPSRedirectMiddleware.

Tests cover:
- AES encryption / decryption correctness for all sensitive fields
- Edge cases: empty strings, None-like values, tampered ciphertext
- Uniqueness: same plaintext produces different ciphertext each call (random IV)
- HTTPS redirect middleware behaviour (production vs development)
- HSTS header injection

Requirements: 16.1, 16.2
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response


# ---------------------------------------------------------------------------
# EncryptionService unit tests
# ---------------------------------------------------------------------------


class TestEncryptionService:
    """Tests for app.core.encryption.EncryptionService."""

    def _make_service(self) -> "EncryptionService":
        """Return a fresh EncryptionService instance."""
        from app.core.encryption import EncryptionService
        return EncryptionService()

    # --- basic round-trip ---------------------------------------------------

    def test_encrypt_decrypt_round_trip(self):
        """Encrypting then decrypting a value returns the original plaintext."""
        enc = self._make_service()
        plaintext = "my-secret-oauth-token-abc123"
        ciphertext = enc.encrypt(plaintext)
        assert enc.decrypt(ciphertext) == plaintext

    def test_round_trip_whatsapp_token(self):
        """Round-trip for a realistic WhatsApp access token value."""
        enc = self._make_service()
        token = "EAAG1234567890ABCDEFGHIJKLMNOPabcdefghijklmnopqrstuvwxyz"
        assert enc.decrypt(enc.encrypt(token)) == token

    def test_round_trip_google_access_token(self):
        """Round-trip for a realistic Google Calendar access token."""
        enc = self._make_service()
        token = "ya29.a0AfH6SMC_example_access_token_long_value_here"
        assert enc.decrypt(enc.encrypt(token)) == token

    def test_round_trip_google_refresh_token(self):
        """Round-trip for a realistic Google Calendar refresh token."""
        enc = self._make_service()
        token = "1//0eXampleRefreshTokenValue-Long_string_here_for_refresh"
        assert enc.decrypt(enc.encrypt(token)) == token

    def test_round_trip_special_characters(self):
        """Tokens with special characters survive encryption round-trip."""
        enc = self._make_service()
        token = "token!@#$%^&*()_+-=[]{}|;:',.<>?/~`"
        assert enc.decrypt(enc.encrypt(token)) == token

    def test_round_trip_unicode(self):
        """Unicode strings survive encryption round-trip."""
        enc = self._make_service()
        token = "token-café-日本語-🔑"
        assert enc.decrypt(enc.encrypt(token)) == token

    # --- ciphertext properties ---------------------------------------------

    def test_ciphertext_differs_from_plaintext(self):
        """Ciphertext must not equal the original plaintext."""
        enc = self._make_service()
        plaintext = "secret"
        ciphertext = enc.encrypt(plaintext)
        assert ciphertext != plaintext

    def test_encrypt_produces_fernet_token(self):
        """Encrypted output starts with the Fernet token prefix."""
        enc = self._make_service()
        ciphertext = enc.encrypt("any-token")
        # Fernet tokens always start with 'gAAAAA' when base64url-decoded
        assert ciphertext.startswith("gAAAAA")

    def test_is_encrypted_true_for_ciphertext(self):
        """is_encrypted returns True for a properly encrypted value."""
        enc = self._make_service()
        ciphertext = enc.encrypt("some-token")
        assert enc.is_encrypted(ciphertext) is True

    def test_is_encrypted_false_for_plaintext(self):
        """is_encrypted returns False for a plain (unencrypted) string."""
        enc = self._make_service()
        assert enc.is_encrypted("plain-text-token") is False

    def test_same_plaintext_different_ciphertext(self):
        """Encrypting the same value twice produces different ciphertexts (random IV)."""
        enc = self._make_service()
        plaintext = "same-value"
        ct1 = enc.encrypt(plaintext)
        ct2 = enc.encrypt(plaintext)
        assert ct1 != ct2  # Fernet uses a random IV each time

    def test_two_ciphertexts_both_decrypt_correctly(self):
        """Both distinct ciphertexts for the same plaintext decrypt to the original."""
        enc = self._make_service()
        plaintext = "same-value"
        ct1 = enc.encrypt(plaintext)
        ct2 = enc.encrypt(plaintext)
        assert enc.decrypt(ct1) == plaintext
        assert enc.decrypt(ct2) == plaintext

    # --- edge cases: empty / null-like --------------------------------------

    def test_encrypt_empty_string_returns_empty(self):
        """Encrypting an empty string returns an empty string."""
        enc = self._make_service()
        assert enc.encrypt("") == ""

    def test_decrypt_empty_string_returns_empty(self):
        """Decrypting an empty string returns an empty string."""
        enc = self._make_service()
        assert enc.decrypt("") == ""

    # --- tampered / invalid ciphertext --------------------------------------

    def test_decrypt_tampered_ciphertext_returns_empty(self):
        """Decrypting a tampered ciphertext returns empty string (authenticated enc)."""
        enc = self._make_service()
        ciphertext = enc.encrypt("original-token")
        # Flip a character in the middle of the ciphertext
        mid = len(ciphertext) // 2
        tampered = ciphertext[:mid] + ("X" if ciphertext[mid] != "X" else "Y") + ciphertext[mid + 1:]
        result = enc.decrypt(tampered)
        assert result == ""

    def test_decrypt_garbage_returns_empty(self):
        """Decrypting arbitrary garbage returns empty string, not an exception."""
        enc = self._make_service()
        assert enc.decrypt("not-a-valid-fernet-token") == ""

    def test_decrypt_wrong_key_returns_empty(self):
        """Ciphertext produced by one key cannot be decrypted by a different key."""
        import importlib
        import app.core.encryption as enc_module

        # Build enc1 with default settings
        enc1 = enc_module.EncryptionService()
        ciphertext = enc1.encrypt("secret")

        # Patch settings at the module level so the new instance sees a different key
        original_key = enc_module.settings.SECRET_KEY
        try:
            enc_module.settings.SECRET_KEY = "completely-different-secret-key-xyz-not-original"
            enc2 = enc_module.EncryptionService()
            result = enc2.decrypt(ciphertext)
        finally:
            enc_module.settings.SECRET_KEY = original_key

        assert result == ""

    # --- consistency across instances ---------------------------------------

    def test_consistent_key_derivation_across_instances(self):
        """Two EncryptionService instances with the same SECRET_KEY can cross-decrypt."""
        from app.core.encryption import EncryptionService
        enc1 = EncryptionService()
        enc2 = EncryptionService()
        ciphertext = enc1.encrypt("cross-instance-token")
        assert enc2.decrypt(ciphertext) == "cross-instance-token"


# ---------------------------------------------------------------------------
# HTTPSRedirectMiddleware unit tests
# ---------------------------------------------------------------------------


class TestHTTPSRedirectMiddleware:
    """Tests for app.middleware.https_redirect_middleware.HTTPSRedirectMiddleware."""

    def _make_app(self, force_https: bool) -> TestClient:
        """Create a minimal FastAPI app with HTTPSRedirectMiddleware configured."""
        from app.middleware.https_redirect_middleware import HTTPSRedirectMiddleware

        test_app = FastAPI()

        @test_app.get("/test")
        def handler():
            return {"ok": True}

        @test_app.get("/health")
        def health():
            return {"status": "healthy"}

        with patch("app.middleware.https_redirect_middleware.settings") as mock_settings:
            mock_settings.FORCE_HTTPS = force_https
            test_app.add_middleware(HTTPSRedirectMiddleware)
            # Build a client that does NOT follow redirects so we can inspect 301s
            client = TestClient(test_app, base_url="http://testserver", follow_redirects=False)

        return client, test_app, mock_settings

    def test_redirect_disabled_in_development(self):
        """When FORCE_HTTPS=False, HTTP requests are served normally."""
        from app.middleware.https_redirect_middleware import HTTPSRedirectMiddleware

        app_ = FastAPI()

        @app_.get("/test")
        def _():
            return {"ok": True}

        with patch("app.middleware.https_redirect_middleware.settings") as ms:
            ms.FORCE_HTTPS = False
            app_.add_middleware(HTTPSRedirectMiddleware)
            client = TestClient(app_, base_url="http://testserver", follow_redirects=False)
            response = client.get("/test")

        assert response.status_code == 200

    def test_redirect_to_https_in_production(self):
        """When FORCE_HTTPS=True, HTTP requests are redirected 301 to HTTPS."""
        from app.middleware.https_redirect_middleware import HTTPSRedirectMiddleware

        app_ = FastAPI()

        @app_.get("/test")
        def _():
            return {"ok": True}

        with patch("app.middleware.https_redirect_middleware.settings") as ms:
            ms.FORCE_HTTPS = True
            app_.add_middleware(HTTPSRedirectMiddleware)
            client = TestClient(app_, base_url="http://testserver", follow_redirects=False)
            response = client.get("/test")

        assert response.status_code == 301
        location = response.headers.get("location", "")
        assert location.startswith("https://")

    def test_hsts_header_on_https_response(self):
        """When FORCE_HTTPS=True and request is already HTTPS, HSTS header is set."""
        from app.middleware.https_redirect_middleware import HTTPSRedirectMiddleware, _HSTS_HEADER

        app_ = FastAPI()

        @app_.get("/test")
        def _():
            return {"ok": True}

        with patch("app.middleware.https_redirect_middleware.settings") as ms:
            ms.FORCE_HTTPS = True
            app_.add_middleware(HTTPSRedirectMiddleware)
            # Use HTTPS base URL so the middleware sees it as secure
            client = TestClient(app_, base_url="https://testserver", follow_redirects=False)
            response = client.get("/test")

        assert response.status_code == 200
        assert "Strict-Transport-Security" in response.headers
        hsts = response.headers["Strict-Transport-Security"]
        assert "max-age=" in hsts
        assert "includeSubDomains" in hsts

    def test_x_forwarded_proto_https_not_redirected(self):
        """Requests with X-Forwarded-Proto: https (behind proxy) are not redirected."""
        from app.middleware.https_redirect_middleware import HTTPSRedirectMiddleware

        app_ = FastAPI()

        @app_.get("/test")
        def _():
            return {"ok": True}

        with patch("app.middleware.https_redirect_middleware.settings") as ms:
            ms.FORCE_HTTPS = True
            app_.add_middleware(HTTPSRedirectMiddleware)
            client = TestClient(app_, base_url="http://testserver", follow_redirects=False)
            # Simulate nginx setting X-Forwarded-Proto after TLS termination
            response = client.get("/test", headers={"X-Forwarded-Proto": "https"})

        # Should not redirect since proxy indicates HTTPS
        assert response.status_code == 200

    def test_acme_challenge_not_redirected(self):
        """Let's Encrypt ACME challenge path is exempt from HTTPS redirect."""
        from app.middleware.https_redirect_middleware import HTTPSRedirectMiddleware

        app_ = FastAPI()

        @app_.get("/.well-known/acme-challenge/token")
        def _():
            return {"challenge": "abc"}

        with patch("app.middleware.https_redirect_middleware.settings") as ms:
            ms.FORCE_HTTPS = True
            app_.add_middleware(HTTPSRedirectMiddleware)
            client = TestClient(app_, base_url="http://testserver", follow_redirects=False)
            response = client.get("/.well-known/acme-challenge/token")

        # ACME path must never redirect (Let's Encrypt uses plain HTTP)
        assert response.status_code == 200
