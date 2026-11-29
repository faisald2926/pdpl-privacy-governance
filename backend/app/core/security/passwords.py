"""Password hashing (argon2id), policy and generation."""

from __future__ import annotations

import secrets
import string
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.errors import ApiError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256
_ALPHABET = string.ascii_letters + string.digits

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _hasher.hash(secrets.token_urlsafe(16))


def burn_verification_time(password: str) -> None:
    """Spend the time of a real verification so unknown usernames are not distinguishable."""
    verify_password(_dummy_hash(), password)


def check_password_policy(password: str) -> None:
    """Raise `weak_password` unless the password meets the platform policy."""
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH or password.isspace():
        raise ApiError(
            422,
            "weak_password",
            {"min_length": MIN_PASSWORD_LENGTH, "max_length": MAX_PASSWORD_LENGTH},
        )


def generate_password(length: int = 16) -> str:
    """A random letters-and-digits password (used for temporary passwords)."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))
