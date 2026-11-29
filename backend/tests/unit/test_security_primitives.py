"""Password hashing and policy, session tokens and the secret box."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet

from app.core.db import utcnow
from app.core.errors import ApiError
from app.core.security.passwords import (
    check_password_policy,
    generate_password,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.core.security.secret_box import SecretBox, SecretDecryptionError
from app.core.security.tokens import decode_session_token, issue_session_token
from tests.conftest import make_settings

SECRET = "s" * 48


def test_password_hashing() -> None:
    hashed = hash_password("correct horse battery")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "correct horse battery")
    assert not verify_password(hashed, "wrong")
    assert not verify_password("not-a-hash", "anything")
    assert not needs_rehash(hashed)


def test_password_policy() -> None:
    check_password_policy("twelve chars")
    for weak in ("short", " " * 20, "x" * 300):
        with pytest.raises(ApiError) as info:
            check_password_policy(weak)
        assert info.value.code == "weak_password"
    generated = generate_password(20)
    assert len(generated) == 20
    assert generated.isalnum()


def test_session_tokens() -> None:
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    now = utcnow()
    token = issue_session_token(
        SECRET,
        user_id=user_id,
        session_id=session_id,
        issued_at=now,
        expires_at=now + timedelta(hours=8),
    )
    claims = decode_session_token(SECRET, token)
    assert claims is not None
    assert (claims.user_id, claims.session_id) == (user_id, session_id)
    assert decode_session_token("t" * 48, token) is None  # wrong key
    assert decode_session_token(SECRET, token + "x") is None  # tampered
    expired = issue_session_token(
        SECRET,
        user_id=user_id,
        session_id=session_id,
        issued_at=now - timedelta(hours=9),
        expires_at=now - timedelta(hours=1),
    )
    assert decode_session_token(SECRET, expired) is None


def test_secret_box_round_trip() -> None:
    box = SecretBox(Fernet.generate_key().decode())
    token = box.encrypt("p@ss wörd")
    assert "p@ss" not in token
    assert box.decrypt(token) == "p@ss wörd"
    with pytest.raises(SecretDecryptionError):
        SecretBox(Fernet.generate_key().decode()).decrypt(token)
    with pytest.raises(SecretDecryptionError):
        box.decrypt("garbage")


def test_secret_box_uses_the_configured_key() -> None:
    settings = make_settings("postgresql+psycopg://unused@localhost/unused")
    box = SecretBox.from_settings(settings)
    same = SecretBox(settings.encryption_key.get_secret_value())
    assert same.decrypt(box.encrypt("x")) == "x"
