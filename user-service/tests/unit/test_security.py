"""Unit tests of password hashing and JWT handling (app/security.py). No HTTP, no database."""
import time

import jwt
import pytest

from app import security


# ---------- Passwords ----------
def test_hash_is_salted_and_verifiable():
    h1, h2 = security.hash_password("password123"), security.hash_password("password123")
    assert h1 != h2  # random salt: same password, different hashes
    assert security.verify_password("password123", h1)
    assert security.verify_password("password123", h2)
    assert not security.verify_password("wrong-pass", h1)


def test_hash_format_is_salt_dollar_digest():
    salt_hex, digest_hex = security.hash_password("password123").split("$")
    assert len(bytes.fromhex(salt_hex)) == 16
    assert len(bytes.fromhex(digest_hex)) == 32  # SHA-256
    assert "password123" not in salt_hex + digest_hex


@pytest.mark.parametrize("stored", ["", "no-dollar-sign", "a$b$c"])
def test_malformed_hash_without_one_dollar_is_rejected(stored):
    assert security.verify_password("password123", stored) is False


@pytest.mark.xfail(
    raises=ValueError,
    strict=True,
    reason="KNOWN BUG: verify_password does not catch the ValueError of bytes.fromhex(), "
    "so a corrupted hash in the database makes /auth/login answer 500 instead of 401",
)
@pytest.mark.parametrize("stored", ["zz$zz", "abc$def"])
def test_malformed_hex_hash_is_rejected_not_crashing(stored):
    assert security.verify_password("password123", stored) is False


# ---------- Tokens ----------
def test_token_roundtrip():
    claims = security.decode_access_token(security.create_access_token(7, "a@b.com"))
    assert claims["sub"] == "7" and claims["email"] == "a@b.com"
    assert claims["exp"] - claims["iat"] == security.JWT_EXPIRE_SECONDS
    assert abs(claims["iat"] - time.time()) < 5


def test_expired_token_is_rejected(monkeypatch):
    monkeypatch.setattr(security, "JWT_EXPIRE_SECONDS", -10)
    token = security.create_access_token(1, "a@b.com")
    with pytest.raises(jwt.ExpiredSignatureError):
        security.decode_access_token(token)


def test_token_signed_with_another_secret_is_rejected():
    forged = jwt.encode({"sub": "1", "exp": 9999999999}, "attacker-secret", algorithm="HS256")
    with pytest.raises(jwt.InvalidSignatureError):
        security.decode_access_token(forged)


def test_unsigned_alg_none_token_is_rejected():
    forged = jwt.encode({"sub": "1", "exp": 9999999999}, None, algorithm="none")
    with pytest.raises(jwt.InvalidTokenError):
        security.decode_access_token(forged)


def test_tampered_payload_is_rejected():
    header, _, signature = security.create_access_token(1, "a@b.com").split(".")
    other_payload = jwt.encode({"sub": "999", "exp": 9999999999}, "x", algorithm="HS256").split(".")[1]
    with pytest.raises(jwt.InvalidSignatureError):
        security.decode_access_token(f"{header}.{other_payload}.{signature}")
