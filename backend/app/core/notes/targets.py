"""Note targets: which objects take notes, who may read and write them, and their state.

Modules declare targets in `ModuleSpec.note_targets` (kind -> `NoteTargetSpec`). A target is
*active* when its module is installed, enabled and declares the kind; otherwise its notes are
*read-only* (greyed out with a reason) and never deleted.

`catalog_note_targets` and `risk_note_targets` build ready-made declarations for a module that
provides the catalog or risk explore capability, so declaring targets is one line:

    note_targets=catalog_note_targets(read=READ, write=REVIEW, hrefs={"table": "/m/…?focus={id}"})
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

import structlog
from sqlalchemy.orm import Session

from app.core.contracts.catalog import CATALOG_QUERY, CatalogExploreQuery, CatalogQuery
from app.core.contracts.risk import RISK_QUERY, RiskExploreQuery
from app.core.i18n import LocalizedText
from app.core.logging import exception_fields
from app.core.module_spec import (
    NoteResolver,
    NoteTargetContext,
    NoteTargetInfo,
    NoteTargetSpec,
)
from app.core.notes.refs import ObjectRef
from app.core.registry import ModuleRegistry
from app.core.security.principal import CurrentUser

log = structlog.get_logger(__name__)

# Why a target's notes are read-only (i18n keys in the web app's `notes` namespace).
REASON_MODULE_DISABLED = "notes.target.module_disabled"
REASON_MODULE_MISSING = "notes.target.module_missing"
REASON_KIND_UNKNOWN = "notes.target.kind_unknown"
REASON_OBJECT_MISSING = "notes.target.object_missing"

ResolveStatus = Literal["found", "hidden", "missing", "unknown"]


@dataclass(frozen=True)
class TargetAccess:
    """A target's declaration and state, as seen right now."""

    ref: ObjectRef
    spec: NoteTargetSpec | None  # None when the module is missing or does not declare the kind
    module_installed: bool
    module_enabled: bool
    reason: str | None  # None = active (notes can be added and changed)

    @property
    def active(self) -> bool:
        return self.reason is None

    @property
    def draftable(self) -> bool:
        return self.active and self.spec is not None and self.spec.draft_facts is not None


@dataclass(frozen=True)
class ResolvedTarget:
    status: ResolveStatus  # found | hidden (exists, not for this viewer) | missing | unknown
    info: NoteTargetInfo | None = None


def declared_targets(registry: ModuleRegistry) -> dict[tuple[str, str], NoteTargetSpec]:
    """(module, kind) -> spec for every discovered module, enabled or not."""
    return {
        (spec.key, kind): target
        for spec in registry.modules
        for kind, target in spec.note_targets.items()
    }


def target_access(session: Session, registry: ModuleRegistry, ref: ObjectRef) -> TargetAccess:
    module = registry.get(ref.module)
    if module is None:
        return TargetAccess(ref, None, False, False, REASON_MODULE_MISSING)
    enabled = registry.is_enabled(session, ref.module)
    spec = module.note_targets.get(ref.kind)
    if spec is None:
        return TargetAccess(ref, None, True, enabled, REASON_KIND_UNKNOWN)
    if not enabled:
        return TargetAccess(ref, spec, True, False, REASON_MODULE_DISABLED)
    return TargetAccess(ref, spec, True, True, None)


def resolve_target(
    session: Session,
    registry: ModuleRegistry,
    access: TargetAccess,
    viewer: CurrentUser | None,
) -> ResolvedTarget:
    """Ask the module's resolver about the object (only while the target is active)."""
    spec = access.spec
    if spec is None or spec.resolve is None or not access.module_enabled:
        return ResolvedTarget("unknown")
    context = NoteTargetContext(
        session=session,
        viewer=viewer,
        capability=lambda name: registry.capability(name, session),
    )
    try:
        with session.begin_nested():
            info = spec.resolve(context, access.ref.object_id)
    except Exception as exc:  # noqa: BLE001 - a failing resolver must not break notes
        log.warning(
            "note_target_resolve_failed", target=access.ref.target_type, **exception_fields(exc)
        )
        return ResolvedTarget("unknown")
    if info is None:
        return ResolvedTarget("missing")
    return ResolvedTarget("found" if info.visible else "hidden", info)


# ------------------------------------------------------------------ ready-made declarations


def _href(hrefs: Mapping[str, str] | None, kind: str, object_id: str) -> str | None:
    template = (hrefs or {}).get(kind)
    return template.replace("{id}", object_id) if template else None


def _catalog(context: NoteTargetContext) -> CatalogExploreQuery | None:
    provider = context.capability(CATALOG_QUERY)
    return provider if isinstance(provider, CatalogExploreQuery) else None


def _risk(context: NoteTargetContext) -> RiskExploreQuery | None:
    provider = context.capability(RISK_QUERY)
    return provider if isinstance(provider, RiskExploreQuery) else None


def _name(text: str) -> LocalizedText:
    """Identifiers (table and system names) read the same in both languages."""
    return LocalizedText(en=text, ar=text)


def catalog_note_targets(
    *, read: str, write: str, hrefs: Mapping[str, str] | None = None
) -> dict[str, NoteTargetSpec]:
    """Targets `source`, `table`, `column` and `domain` of a module providing `catalog.query`
    with the explore extension. `hrefs`: kind -> deep link with `{id}`, e.g.
    `{"table": "/m/discovery/catalog?focus={id}"}`."""

    def source(context: NoteTargetContext, object_id: str) -> NoteTargetInfo | None:
        catalog = _catalog(context)
        if catalog is None:
            return None
        found = next((s for s in catalog.sources(viewer_roles=None) if s.id == object_id), None)
        if found is None:
            return None
        visible = any(s.id == object_id for s in catalog.sources(viewer_roles=context.viewer_roles))
        return NoteTargetInfo(_name(found.name), _href(hrefs, "source", object_id), visible)

    def table(context: NoteTargetContext, object_id: str) -> NoteTargetInfo | None:
        catalog = _catalog(context)
        if catalog is None:
            return None
        found = catalog.table(object_id, viewer_roles=None)
        if found is None:
            return None
        visible = catalog.table(object_id, viewer_roles=context.viewer_roles) is not None
        label = _name(f"{found.table} · {found.system}")
        return NoteTargetInfo(label, _href(hrefs, "table", object_id), visible)

    def column(context: NoteTargetContext, object_id: str) -> NoteTargetInfo | None:
        provider = context.capability(CATALOG_QUERY)
        if not isinstance(provider, CatalogQuery):
            return None
        found = provider.element(object_id)
        if found is None:
            return None
        visible = True
        if isinstance(provider, CatalogExploreQuery) and context.viewer_roles is not None:
            names = {s.name for s in provider.sources(viewer_roles=context.viewer_roles)}
            visible = found.system in names
        label = _name(f"{found.table}.{found.column} · {found.system}")
        return NoteTargetInfo(label, _href(hrefs, "column", object_id), visible)

    def domain(context: NoteTargetContext, object_id: str) -> NoteTargetInfo | None:
        catalog = _catalog(context)
        if catalog is None:
            return None
        found = next((d for d in catalog.domains(viewer_roles=None) if d.id == object_id), None)
        if found is None:
            return None
        visible = any(d.id == object_id for d in catalog.domains(viewer_roles=context.viewer_roles))
        return NoteTargetInfo(found.name, _href(hrefs, "domain", object_id), visible)

    def spec(resolve: NoteResolver, facts: str | None) -> NoteTargetSpec:
        return NoteTargetSpec(read, write, resolve=resolve, draft_facts=facts)

    return {
        "source": spec(source, "catalog.source"),
        "table": spec(table, "catalog.table"),
        "column": spec(column, None),
        "domain": spec(domain, "catalog.domain"),
    }


def risk_note_targets(
    *, read: str, write: str, hrefs: Mapping[str, str] | None = None
) -> dict[str, NoteTargetSpec]:
    """Targets `activity` and `assessment` of a module providing `risk.query` with the explore
    extension."""

    def activity(context: NoteTargetContext, object_id: str) -> NoteTargetInfo | None:
        risk = _risk(context)
        found = risk.activity(object_id) if risk else None
        if found is None:
            return None
        return NoteTargetInfo(found.name, _href(hrefs, "activity", object_id))

    def assessment(context: NoteTargetContext, object_id: str) -> NoteTargetInfo | None:
        risk = _risk(context)
        found = risk.assessment_detail(object_id) if risk else None
        if found is None:
            return None
        label = found.name or _name(found.title)
        return NoteTargetInfo(label, _href(hrefs, "assessment", object_id))

    resolvers: dict[str, tuple[Callable[[NoteTargetContext, str], NoteTargetInfo | None], str]]
    resolvers = {
        "activity": (activity, "risk.activity"),
        "assessment": (assessment, "risk.assessment"),
    }
    return {
        kind: NoteTargetSpec(read, write, resolve=resolve, draft_facts=facts)
        for kind, (resolve, facts) in resolvers.items()
    }
