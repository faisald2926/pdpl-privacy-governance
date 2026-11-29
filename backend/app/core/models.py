"""Imports every core table so `Base.metadata` is complete (Alembic autogenerate, tests)."""

from app.core.audit import AuditEvent
from app.core.db import Base
from app.core.events import Event, EventDelivery
from app.core.jobs import Job
from app.core.notes.models import Note, NoteRevision
from app.core.registry import ModuleState
from app.core.security.models import Permission, Role, User, UserSession
from app.core.settings_store import CoreSetting

__all__ = [
    "AuditEvent",
    "Base",
    "CoreSetting",
    "Event",
    "EventDelivery",
    "Job",
    "ModuleState",
    "Note",
    "NoteRevision",
    "Permission",
    "Role",
    "User",
    "UserSession",
]
