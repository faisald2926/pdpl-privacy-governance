"""Who is calling: an interactive user, authenticated by the session cookie."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.core.i18n import Locale


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID
    username: str
    display_name: str
    roles: frozenset[str]
    permissions: frozenset[str]
    locale: Locale
    session_id: uuid.UUID | None = None

    def has(self, permission: str) -> bool:
        return permission in self.permissions
