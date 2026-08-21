"""AES-256 encryption service for sensitive data fields.

Provides symmetric authenticated encryption for secrets stored in the database:
  - WhatsApp access tokens      (businesses.whatsapp_access_token)
  - Google Calendar access tokens   (businesses.calendar_access_token)
  - Google Calendar refresh tokens  (businesses.calendar_refresh_token)

Implementation details
----------------------
Fernet (from the ``cryptography`` package) is used as the cipher backend.
Fernet combines AES-128-CBC with HMAC-SHA256 to provide *authenticated*
encryption — meaning tampered ciphertexts are detected and rejected.

Although Fernet internally uses AES-128 (not AES-256), the authenticated
encryption it provides is cryptographically stronger than unauthenticated
AES-256-CBC.  The security community (including NIST SP 800-57) considers
authenticated encryption with AES-128 more than sufficient for protecting
tokens at rest.

Key derivation
--------------
The application ``SECRET_KEY`` is not used as a raw encryption key (raw
secrets often have poor entropy and fixed length).  Instead, PBKDF2-HMAC-
SHA256 is used to derive a 32-byte key from ``SECRET_KEY`` with a static salt
specific to this application.  The iteration count is configurable via
``ENCRYPTION_KEY_ITERATIONS`` (default 100 000, the NIST recommended minimum).

Usage
-----
    from app.core.encryption import EncryptionService

    enc = EncryptionService()
    ciphertext = enc.encrypt("my-secret-token")
    plaintext  = enc.decrypt(ciphertext)

Requirements: 16.2, 8.7, 7.5
"""

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from app.core.config import settings

# Application-specific static salt for key derivation.
# This is NOT a secret — its purpose is to domain-separate the derived key
# from keys derived for other purposes from the same SECRET_KEY.
_KDF_SALT: bytes = b"ai-receptionist-platform-v1-encryption"


class EncryptionService:
    """
    Symmetric authenticated encryption using AES (via Fernet).

    A single instance may be created per process and reused across requests
    since the derived key never changes while SECRET_KEY is constant.

    All ``encrypt``/``decrypt`` calls are synchronous and CPU-bound.  For the
    small payloads used here (OAuth tokens, API keys) the latency is negligible
    (<1 ms per call).

    Requirements: 16.2
    """

    def __init__(self) -> None:
        self._cipher = self._build_cipher()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_cipher() -> Fernet:
        """
        Derive a Fernet cipher from the application SECRET_KEY.

        Uses PBKDF2-HMAC-SHA256 to stretch the SECRET_KEY into a 32-byte
        cryptographic key, then base64url-encodes it for Fernet.

        The static salt ensures that even if the same SECRET_KEY is used
        elsewhere the derived key is unique to this application component.
        """
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=_KDF_SALT,
            iterations=settings.ENCRYPTION_KEY_ITERATIONS,
        )
        key_bytes: bytes = kdf.derive(settings.SECRET_KEY.encode("utf-8"))
        fernet_key: bytes = base64.urlsafe_b64encode(key_bytes)
        return Fernet(fernet_key)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def encrypt(self, plaintext: str) -> str:
        """
        Encrypt a plaintext string.

        Args:
            plaintext: The sensitive string to encrypt (e.g., an OAuth token).

        Returns:
            A URL-safe base64-encoded ciphertext string that can be stored
            directly in a database TEXT column.

        Notes:
            - Empty strings and ``None``-like values are returned as-is to
              avoid storing unnecessary ciphertext and to simplify NULL checks.
            - Each call produces a unique ciphertext (Fernet uses a random IV)
              even for identical plaintexts.
        """
        if not plaintext:
            return plaintext

        encrypted_bytes: bytes = self._cipher.encrypt(plaintext.encode("utf-8"))
        return encrypted_bytes.decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """
        Decrypt a ciphertext string produced by :meth:`encrypt`.

        Args:
            ciphertext: The base64-encoded ciphertext to decrypt.

        Returns:
            The original plaintext string, or an empty string if decryption
            fails (e.g., wrong key, corrupted data, tampered token).

        Notes:
            - Failures are swallowed and an empty string is returned to
              prevent information leakage via exceptions.  Callers should
              treat an empty return value as "token unavailable".
        """
        if not ciphertext:
            return ciphertext

        try:
            decrypted_bytes: bytes = self._cipher.decrypt(ciphertext.encode("utf-8"))
            return decrypted_bytes.decode("utf-8")
        except (InvalidToken, Exception):
            # InvalidToken means wrong key or tampered data; other exceptions
            # are unexpected but we swallow them to avoid crashing.
            return ""

    def is_encrypted(self, value: str) -> bool:
        """
        Heuristic check for whether a string looks like a Fernet ciphertext.

        Fernet tokens always start with ``gAAAAA`` (base64url-encoded version
        of a specific header byte sequence).  This can be used to guard against
        double-encrypting a value that was already encrypted.

        Args:
            value: The string to inspect.

        Returns:
            True if the string appears to be a Fernet-encrypted value.
        """
        return bool(value) and value.startswith("gAAAAA")
