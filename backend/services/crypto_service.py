"""Authenticated encryption at rest for hospital WhatsApp credentials using Fernet (AES-128-CBC + HMAC-SHA256)."""

import base64
import hashlib
import logging
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, has_app_context
from config.settings import Config

logger = logging.getLogger(__name__)


def _derive_fernet_key():
    raw_key = ""
    if has_app_context() and current_app.config.get("CREDENTIALS_ENCRYPTION_KEY"):
        raw_key = str(current_app.config["CREDENTIALS_ENCRYPTION_KEY"]).strip()
    elif Config.CREDENTIALS_ENCRYPTION_KEY:
        raw_key = Config.CREDENTIALS_ENCRYPTION_KEY

    if raw_key:
        # Accept either a standard base64 Fernet key (44 chars) or derive deterministically from strong passphrase
        if len(raw_key) == 44:
            try:
                Fernet(raw_key.encode("utf-8"))
                return raw_key.encode("utf-8")
            except Exception:
                pass
        digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)

    # Non-production deterministic derivation from active SECRET_KEY (production fails fast without explicit key)
    secret = (
        current_app.config.get("SECRET_KEY") if has_app_context() else Config.SECRET_KEY
    ) or Config.SECRET_KEY
    digest = hashlib.sha256(f"hospivexa-cred:{secret}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _get_fernet():
    return Fernet(_derive_fernet_key())


def encrypt_secret(plaintext):
    """Encrypt a secret string. Returns None for empty inputs."""
    if plaintext is None:
        return None
    text = str(plaintext).strip()
    if not text:
        return None
    return _get_fernet().encrypt(text.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext):
    """Decrypt an encrypted secret string. Returns None if empty or invalid."""
    if not ciphertext:
        return None
    try:
        return _get_fernet().decrypt(str(ciphertext).encode("utf-8")).decode("utf-8")
    except InvalidToken:
        logger.error("Failed to decrypt stored credential (key mismatch or corrupted ciphertext).")
        return None


def is_credential_set(ciphertext):
    return bool(ciphertext and str(ciphertext).strip())
