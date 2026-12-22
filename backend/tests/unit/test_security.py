"""Unit tests for security utilities — no DB or network required."""
from __future__ import annotations
import pytest
from datetime import timedelta

from app.core.security import (
    create_access_token,
    decode_token,
    get_password_hash,
    verify_password,
    create_refresh_token,
    hash_token,
)


class TestPasswordHashing:
    def test_hash_and_verify(self):
        password = "SecurePassword123!"
        hashed = get_password_hash(password)
        assert hashed != password
        assert verify_password(password, hashed)

    def test_wrong_password_fails(self):
        hashed = get_password_hash("correct_password")
        assert not verify_password("wrong_password", hashed)

    def test_different_hashes_for_same_password(self):
        """bcrypt uses salt — same password produces different hashes."""
        p = "same_password"
        h1 = get_password_hash(p)
        h2 = get_password_hash(p)
        assert h1 != h2
        assert verify_password(p, h1) and verify_password(p, h2)


class TestJWT:
    def test_create_and_decode_token(self):
        data = {"sub": "user-123", "email": "test@example.com", "roles": ["viewer"]}
        token = create_access_token(data)
        assert isinstance(token, str)
        payload = decode_token(token)
        assert payload["sub"] == "user-123"
        assert payload["email"] == "test@example.com"

    def test_expired_token_raises(self):
        data = {"sub": "user-123"}
        token = create_access_token(data, expires_delta=timedelta(seconds=-1))
        with pytest.raises(ValueError, match="Invalid token"):
            decode_token(token)

    def test_tampered_token_raises(self):
        token = create_access_token({"sub": "user-123"})
        tampered = token[:-5] + "XXXXX"
        with pytest.raises(ValueError):
            decode_token(tampered)


class TestRefreshToken:
    def test_generate_refresh_token(self):
        token = create_refresh_token()
        assert len(token) > 40
        assert isinstance(token, str)

    def test_hash_is_deterministic(self):
        token = create_refresh_token()
        assert hash_token(token) == hash_token(token)

    def test_different_tokens_different_hashes(self):
        t1, t2 = create_refresh_token(), create_refresh_token()
        assert hash_token(t1) != hash_token(t2)