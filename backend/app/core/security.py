# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import base64
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

_ENVELOPE_PREFIX = "v1"
_NONCE_BYTES = 12

_SECRET_PATTERNS = [
    # URI credentials: scheme://user:password@host
    re.compile(r"([a-zA-Z0-9+.-]+://[^:\s/@]+:)([^@\s/]+)(@)"),
    # Bearer tokens
    re.compile(r"(Bearer\s+)([A-Za-z0-9\-_=]+\.[A-Za-z0-9\-_=]+\.?[A-Za-z0-9\-_=]*)", re.IGNORECASE),
    # Key-value secrets such as password=..., token='...', api_key="..."
    re.compile(
        r"(\b(?:password|passwd|pwd|secret|token|api_key|private_key|access_key)\s*[:=]\s*['\"]?)([^'\",\s;]+)(['\"]?)",
        re.IGNORECASE,
    ),
]


def _get_master_key() -> bytes:
    raw_b64 = settings.teliv_master_key_b64 or os.environ.get("TELIV_MASTER_KEY_B64", "")
    if not raw_b64:
        raise RuntimeError("TELIV_MASTER_KEY_B64 is not configured")
    try:
        key = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 encoding for TELIV_MASTER_KEY_B64") from exc
    if len(key) != 32:
        raise ValueError("TELIV_MASTER_KEY_B64 must decode to exactly 32 bytes for AES-256-GCM")
    return key


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a sensitive credential string using AES-256-GCM with a random 96-bit nonce."""
    if not isinstance(plaintext, str) or not plaintext:
        raise ValueError("Secret plaintext must be a non-empty string")
    aesgcm = AESGCM(_get_master_key())
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    nonce_b64 = base64.urlsafe_b64encode(nonce).decode("ascii")
    ct_b64 = base64.urlsafe_b64encode(ciphertext).decode("ascii")
    return f"{_ENVELOPE_PREFIX}:{nonce_b64}:{ct_b64}"


def decrypt_secret(token: str) -> str:
    """Decrypt an AES-256-GCM envelope produced by encrypt_secret."""
    if not isinstance(token, str) or token.count(":") != 2:
        raise ValueError("Malformed encrypted secret envelope")
    prefix, nonce_b64, ct_b64 = token.split(":", 2)
    if prefix != _ENVELOPE_PREFIX:
        raise ValueError("Unsupported encryption envelope version")
    try:
        nonce = base64.urlsafe_b64decode(nonce_b64.encode("ascii"))
        ciphertext = base64.urlsafe_b64decode(ct_b64.encode("ascii"))
        aesgcm = AESGCM(_get_master_key())
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)
        return plaintext.decode("utf-8")
    except (InvalidTag, ValueError, Exception) as exc:
        raise ValueError("Failed to decrypt or authenticate secret") from exc


def hash_password(password: str) -> str:
    """Hash a user password with bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def _get_jwt_secret() -> str:
    secret = settings.jwt_secret_key or os.environ.get("JWT_SECRET_KEY", "")
    if not secret:
        raise RuntimeError("JWT_SECRET_KEY is not configured")
    return secret


def create_access_token(
    subject: str,
    is_superadmin: bool = False,
    expires_minutes: int | None = None,
) -> str:
    """Mint a signed HS256 JWT access token."""
    expire_delta = timedelta(minutes=expires_minutes or settings.jwt_expire_minutes)
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "is_superadmin": is_superadmin,
        "iat": now,
        "exp": now + expire_delta,
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token, raising ValueError on failure."""
    try:
        return jwt.decode(token, _get_jwt_secret(), algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise ValueError("Invalid or expired authentication token") from exc


def scrub_secrets(text: str) -> str:
    """Redact passwords, DSN credentials, bearer tokens, and secret key-value pairs."""
    if not text:
        return text
    scrubbed = text
    scrubbed = _SECRET_PATTERNS[0].sub(r"\1[REDACTED]\3", scrubbed)
    scrubbed = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]", scrubbed)
    scrubbed = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]\3", scrubbed)
    return scrubbed


class SecretScrubbingFilter(logging.Filter):
    """Logging filter that scrubs credential material from log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = scrub_secrets(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: scrub_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    scrub_secrets(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
        return True
