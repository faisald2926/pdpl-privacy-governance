"""Session tokens: short-lived HS256 JWTs carried in an httpOnly cookie."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

import jwt

SESSION_COOKIE = "mizan_session"  # part of the API contract (docs/api-platform.md)
ALGORITHM = "HS256"
ISSUER = "mizan"
AUDIENCE = "mizan-web"


@dataclass(frozen=True)
class SessionClaims:
    user_id: uuid.UUID
    session_id: uuid.UUID


def issue_session_token(
    secret: str,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    issued_at: datetime,
    expires_at: datetime,
) -> str:
    claims = {
        "sub": str(user_id),
        "jti": str(session_id),
        "iat": issued_at,
        "exp": expires_at,
        "iss": ISSUER,
        "aud": AUDIENCE,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_session_token(secret: str, token: str) -> SessionClaims | None:
    """Claims of a valid, unexpired token; None for anything else."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["sub", "jti", "exp", "iat"]},
        )
        return SessionClaims(user_id=uuid.UUID(claims["sub"]), session_id=uuid.UUID(claims["jti"]))
    except (jwt.PyJWTError, ValueError, TypeError):
        return None
