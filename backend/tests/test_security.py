import pytest

from app.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    scrub_secrets,
    verify_password,
)


def test_aes_256_gcm_roundtrip_and_unique_nonces() -> None:
    secret = "Super$ecretDBPassword!99"
    token1 = encrypt_secret(secret)
    token2 = encrypt_secret(secret)

    assert token1 != secret
    assert token1 != token2
    assert token1.startswith("v1:")
    assert decrypt_secret(token1) == secret
    assert decrypt_secret(token2) == secret


def test_aes_256_gcm_rejects_tampered_ciphertext() -> None:
    token = encrypt_secret("my-private-token")
    prefix, nonce, ciphertext = token.split(":", 2)
    tampered_char = "A" if ciphertext[0] != "A" else "B"
    tampered = f"{prefix}:{nonce}:{tampered_char}{ciphertext[1:]}"

    with pytest.raises(ValueError):
        decrypt_secret(tampered)


def test_password_hashing_and_verification() -> None:
    raw = "P@ssw0rd!2026"
    hashed = hash_password(raw)
    assert hashed != raw
    assert verify_password(raw, hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_jwt_create_and_decode_rejects_invalid() -> None:
    token = create_access_token(subject="user-123", is_superadmin=False, expires_minutes=15)
    payload = decode_access_token(token)
    assert payload["sub"] == "user-123"
    assert payload["is_superadmin"] is False

    with pytest.raises(ValueError):
        decode_access_token(token + "tampered")


def test_scrub_secrets_masks_credentials_and_tokens() -> None:
    raw_log = (
        "Failed connecting postgresql+asyncpg://admin:MySecretPass123@db.internal:5432/prod "
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def "
        "password=TopSecretValue token='abc123xyz'"
    )
    scrubbed = scrub_secrets(raw_log)
    assert "MySecretPass123" not in scrubbed
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in scrubbed
    assert "TopSecretValue" not in scrubbed
    assert "abc123xyz" not in scrubbed
    assert "[REDACTED]" in scrubbed
