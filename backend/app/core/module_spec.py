"""The module contract: what a package under app/modules/<key>/ exports as `module`."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.contracts.common import DashboardSummary, ModuleStatus
from app.core.events import EventHandler
from app.core.i18n import LocalizedText
from app.core.jobs import JobHandler
from app.core.security.principal import CurrentUser

MODULE_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
PERMISSION_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
NOTE_KIND_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


@dataclass(frozen=True)
class PermissionSpec:
    key: str  # "<area>.<action>", e.g. "discovery.scan"
    name: LocalizedText


# --- Note targets (additive). A module lists the kinds of objects people may attach notes to;
# the core notes service (app/core/notes) addresses them as "<module>:<kind>:<id>".


@dataclass(frozen=True)
class NoteTargetInfo:
    """What a resolver says about one object: its display label and where it lives in the UI."""

    label: LocalizedText
    href: str | None = None  # deep link in the web app, e.g. "/m/discovery/catalog?focus=<id>"
    visible: bool = True  # False: the object exists, but this viewer may not see it


@dataclass(frozen=True)
class NoteTargetContext:
    """What a resolver may use: the session, the viewer (None = system) and capabilities."""

    session: Session
    viewer: CurrentUser | None
    capability: Callable[[str], object | None]

    @property
    def viewer_roles(self) -> frozenset[str] | None:
        """Roles to pass to explore capabilities (None = a system caller, no filtering)."""
        return None if self.viewer is None else frozenset(self.viewer.roles)


NoteResolver = Callable[[NoteTargetContext, str], NoteTargetInfo | None]  # None = not found


@dataclass(frozen=True)
class NoteTargetSpec:
    """One kind of object that takes notes, e.g. Discovery's "table".

    Reading notes on such an object needs `read_permission`, writing (adding, editing,
    confirming AI drafts, pinning) needs `write_permission`. `resolve` labels an object and
    checks it exists and is visible to the viewer. `draft_facts` names the explore facts an AI
    draft may use ("catalog.table", "catalog.domain", "catalog.source", "risk.activity",
    "risk.assessment"); None = no AI drafting for this kind.
    """

    read_permission: str
    write_permission: str
    resolve: NoteResolver | None = None
    draft_facts: str | None = None


@dataclass(frozen=True)
class StatusContext:
    """What a module's `status` callable may look at."""

    session: Session
    settings: Settings
    capability_available: Callable[[str], bool]


StatusFn = Callable[[StatusContext], ModuleStatus]
CapabilityFactory = Callable[[Session], object]
DashboardFn = Callable[[Session, CurrentUser], DashboardSummary]
SeedFn = Callable[[Session], None]


@dataclass(frozen=True)
class ModuleSpec:
    key: str  # also the URL segment (/api/m/<key>) and the table prefix
    name: LocalizedText
    description: LocalizedText
    order: int  # navigation order
    status: StatusFn  # ready | needs_setup | degraded | disabled + reason key
    router: APIRouter | None = None  # mounted at /api/m/<key>
    permissions: list[PermissionSpec] = field(default_factory=list)
    default_role_grants: dict[str, list[str]] = field(default_factory=dict)  # role -> permissions
    provides: Mapping[str, CapabilityFactory] = field(default_factory=dict)  # e.g. "catalog.query"
    consumes: list[str] = field(default_factory=list)  # soft dependencies on capabilities
    # event type -> handler
    event_handlers: Mapping[str, EventHandler] = field(default_factory=dict)
    job_handlers: Mapping[str, JobHandler] = field(default_factory=dict)  # job kind -> handler
    migrations_dir: Path | None = None  # this module's Alembic versions (branch label = key)
    seed_demo: SeedFn | None = None
    dashboard: DashboardFn | None = None  # KPIs + pending-review count for the home page
    # kind -> spec: objects that take notes ("<key>:<kind>:<id>"), see NoteTargetSpec
    note_targets: Mapping[str, NoteTargetSpec] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not MODULE_KEY_PATTERN.match(self.key):
            raise ValueError(f"invalid module key: {self.key!r}")
        declared = {p.key for p in self.permissions}
        for spec in self.permissions:
            if not PERMISSION_KEY_PATTERN.match(spec.key):
                raise ValueError(f"{self.key}: invalid permission key {spec.key!r}")
        for role, granted in self.default_role_grants.items():
            unknown = set(granted) - declared
            if unknown:
                raise ValueError(f"{self.key}: role {role!r} granted undeclared {sorted(unknown)}")
        for kind, target in self.note_targets.items():
            if not NOTE_KIND_PATTERN.match(kind):
                raise ValueError(f"{self.key}: invalid note target kind {kind!r}")
            for permission in (target.read_permission, target.write_permission):
                if not PERMISSION_KEY_PATTERN.match(permission):
                    raise ValueError(f"{self.key}: note target {kind!r}: bad {permission!r}")
