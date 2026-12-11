"""Authentication for Workpeg hooks and channel integration clients."""
import hashlib
import hmac
import os
import re


KEY_RE = re.compile(r"^[0-9a-f]{64}$")
ENCRYPTION_KEY = os.environ.get("STAYSYNC_ENCRYPTION_KEY", "")


def key_digest(raw_key):
    """Store only a one-way digest of integration credentials."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def valid_derived_key(value):
    return isinstance(value, str) and KEY_RE.fullmatch(value) is not None


def verify_signature(key, body, signature):
    """Compare HMAC signatures without leaking timing information."""
    if not valid_derived_key(key) or not isinstance(signature, str):
        return False
    expected = hmac.new(key.encode("ascii"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def encrypt_derived_key(key):
    """Encrypt a Workpeg signing key before it is persisted in PostgreSQL."""
    if not valid_derived_key(key):
        raise ValueError("Invalid Workpeg signing key.")
    from cryptography.fernet import Fernet

    return Fernet(ENCRYPTION_KEY.encode("ascii")).encrypt(key.encode("ascii")).decode("ascii")


def decrypt_derived_key(value):
    """Read an encrypted key, migrating a legacy plaintext row if needed."""
    from cryptography.fernet import Fernet, InvalidToken

    try:
        key = Fernet(ENCRYPTION_KEY.encode("ascii")).decrypt(
            value.strip().encode("ascii")
        ).decode("ascii")
    except InvalidToken:
        # Before at-rest encryption was added, the column held 64 hex chars.
        # Return that value so the caller can re-encrypt it on its next write.
        key = value.strip()
    if not valid_derived_key(key):
        raise ValueError("Stored Workpeg signing key cannot be decrypted.")
    return key
