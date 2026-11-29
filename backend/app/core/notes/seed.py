"""Demo notes for the fictional Rawabi Retail (core seed hook, idempotent).

`seed_demo_notes(session, registry)` runs after the modules' own seeds (`app.cli seed-demo`).
It finds Rawabi objects only through the explore capabilities and declared note targets, and
writes:
* three human notes (Arabic and English, one pinned) by the demo privacy officer and data
  steward;
* one template draft that the privacy officer confirmed;
* two unconfirmed drafts (the AI queue).

The drafts are made with the deterministic template, never a model, so the seed is offline and
repeatable; they say so (`generator = template`, fallback reason `demo_seed`). Without the
capabilities or declared targets the hook does nothing and says why.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit, settings_store
from app.core.contracts.catalog import CATALOG_QUERY, CatalogExploreQuery, TableRef
from app.core.contracts.risk import RISK_QUERY, ActivityRef, RiskExploreQuery
from app.core.db import utcnow
from app.core.module_spec import NoteTargetSpec
from app.core.notes.drafting import template_result
from app.core.notes.facts import FactsUnavailableError, gather_facts
from app.core.notes.models import Note, NoteRevision
from app.core.notes.refs import ObjectRef
from app.core.notes.targets import declared_targets, resolve_target, target_access
from app.core.registry import ModuleRegistry
from app.core.security.models import User
from app.core.security.principal import CurrentUser
from app.core.security.sessions import principal_for

log = structlog.get_logger(__name__)

MARKER = "notes.demo_seed"
DEMO_SOURCE = "Rawabi Retail"


@dataclass(frozen=True)
class _Target:
    ref: ObjectRef
    spec: NoteTargetSpec


def _person(session: Session, *usernames: str) -> CurrentUser | None:
    for username in usernames:
        user = session.scalars(select(User).where(User.username == username)).first()
        if user is not None:
            return principal_for(session, user)
    return None


def _target(registry: ModuleRegistry, module: str, kind: str, object_id: str) -> _Target | None:
    spec = declared_targets(registry).get((module, kind))
    return _Target(ObjectRef(module, kind, object_id), spec) if spec else None


def _provider_module(registry: ModuleRegistry, kind: str, facts_key: str) -> str | None:
    """The module whose target `kind` drafts from `facts_key` (e.g. Discovery's tables)."""
    for (module, declared_kind), spec in declared_targets(registry).items():
        if declared_kind == kind and spec.draft_facts == facts_key:
            return module
    return None


def _insert(
    session: Session,
    registry: ModuleRegistry,
    target: _Target,
    author: CurrentUser | None,
    body: str,
    **fields: Any,
) -> Note:
    access = target_access(session, registry, target.ref)
    resolved = resolve_target(session, registry, access, None)
    now = utcnow()
    note = Note(
        id=uuid.uuid4(),
        target_ref=str(target.ref),
        target_module=target.ref.module,
        target_kind=target.ref.kind,
        target_id=target.ref.object_id,
        target_label=resolved.info.label.model_dump() if resolved.info else None,
        read_permission=target.spec.read_permission,
        write_permission=target.spec.write_permission,
        body=body,
        author_id=author.id if author else None,
        author_name=(author.display_name if author else None),
        last_activity_at=now,
        created_at=now,
        updated_at=now,
        **fields,
    )
    session.add(note)
    session.flush()
    action = "drafted" if note.kind == "ai_note" else "created"
    session.add(
        NoteRevision(
            note_id=note.id,
            at=now,
            actor_id=author.id if author else None,
            actor_name=author.display_name if author else None,
            action=action,
            body=body,
            basis=note.basis,
        )
    )
    return note


def _rank_tables(tables: list[TableRef]) -> list[TableRef]:
    return sorted(tables, key=lambda t: (-t.sensitive_columns, -t.personal_columns, t.table))


def _pick(tables: list[TableRef], names: tuple[str, ...], taken: set[str]) -> TableRef:
    """The first table named like one of `names` (the notes are written for them), else the
    most sensitive table not yet used."""
    for name in names:
        found = next((t for t in tables if t.table == name and t.id not in taken), None)
        if found is not None:
            taken.add(found.id)
            return found
    found = next(t for t in tables if t.id not in taken)
    taken.add(found.id)
    return found


def _rank_activities(activities: list[ActivityRef]) -> list[ActivityRef]:
    def sensitive(a: ActivityRef) -> int:
        return sum(1 for e in a.elements if e.pdpl_category == "sensitive")

    return sorted(activities, key=lambda a: (-sensitive(a), -len(a.elements), a.key))


class _Seeder:
    def __init__(self, session: Session, registry: ModuleRegistry) -> None:
        self.session = session
        self.registry = registry
        self.officer = _person(session, "privacy_officer", "officer", "admin")
        self.steward = _person(session, "data_steward", "steward", "admin")
        self.created: list[Note] = []

    def human(
        self,
        target: _Target | None,
        author: CurrentUser | None,
        body: str,
        *,
        pinned: bool = False,
    ) -> None:
        if target is None:
            return
        note = _insert(
            self.session,
            self.registry,
            target,
            author,
            body,
            kind="note",
            pinned=pinned,
            pinned_at=utcnow() if pinned else None,
        )
        self.created.append(note)

    def drafted(self, target: _Target | None, *, confirm_by: CurrentUser | None = None) -> None:
        if target is None or target.spec.draft_facts is None:
            return
        try:
            facts = gather_facts(
                target.spec.draft_facts,
                target.ref.object_id,
                lambda name: self.registry.capability(name, self.session),
                None,
            )
        except FactsUnavailableError:
            return
        result = template_result(facts, "demo_seed")
        note = _insert(
            self.session,
            self.registry,
            target,
            self.steward,
            result.body,
            kind="ai_note",
            basis="ai_suggested",
            generator="template",
            model=None,
            draft=result.meta(),
        )
        if confirm_by is not None:
            now = utcnow()
            note.basis = "confirmed"
            note.confirmed_at = now
            note.confirmed_by_id = confirm_by.id
            note.confirmed_by_name = confirm_by.display_name
            self.session.add(
                NoteRevision(
                    note_id=note.id,
                    at=now,
                    actor_id=confirm_by.id,
                    actor_name=confirm_by.display_name,
                    action="confirmed",
                    body=note.body,
                    basis="confirmed",
                )
            )
        self.created.append(note)

    def finish(self) -> dict[str, Any]:
        for note in self.created:
            audit.record(
                self.session,
                actor=None,
                action="notes.seeded",
                entity_type="note",
                entity_id=note.id,
                summary={"target": note.target_ref, "kind": note.kind, "basis": note.basis},
            )
        created = self.created
        settings_store.set_value(
            self.session, MARKER, {"notes": len(created), "at": utcnow().isoformat()}
        )
        summary = {
            "notes": len(created),
            "human": sum(1 for n in created if n.kind == "note"),
            "drafts_unconfirmed": sum(1 for n in created if n.basis == "ai_suggested"),
            "drafts_confirmed": sum(1 for n in created if n.basis == "confirmed"),
        }
        log.info("notes_demo_seeded", **summary)
        return summary


def seed_demo_notes(session: Session, registry: ModuleRegistry) -> dict[str, Any]:
    """Create the demo notes once; returns what was done (or why nothing was)."""
    if settings_store.get_value(session, MARKER):
        return {"skipped": "already_seeded"}
    catalog = registry.capability(CATALOG_QUERY, session)
    risk = registry.capability(RISK_QUERY, session)
    table_module = _provider_module(registry, "table", "catalog.table")
    activity_module = _provider_module(registry, "activity", "risk.activity")
    if not isinstance(catalog, CatalogExploreQuery) or table_module is None:
        return {"skipped": "catalog_explore_or_targets_missing"}
    source = next((s for s in catalog.sources(viewer_roles=None) if s.name == DEMO_SOURCE), None)
    if source is None:
        return {"skipped": "demo_source_missing"}
    tables = _rank_tables(catalog.tables(source_id=source.id, viewer_roles=None))
    if len(tables) < 3:
        return {"skipped": "demo_catalog_empty"}

    seeder = _Seeder(session, registry)
    officer, steward = seeder.officer, seeder.steward

    def at(module: str, kind: str, object_id: str) -> _Target | None:
        return _target(registry, module, kind, object_id)

    taken: set[str] = set()
    first = _pick(tables, ("customers", "customer"), taken)
    second = _pick(tables, ("orders", "order"), taken)
    third = _pick(tables, (), taken)  # the most sensitive remaining table
    seeder.human(
        at(table_module, "table", first.id),
        steward,
        "راجعتُ هذا الجدول مع فريق ولاء العملاء: بيانات التواصل تُستخدم لإشعارات الطلبات "
        "وللعروض التسويقية معًا.\n\n**المطلوب:** فصل موافقة التسويق عن إشعارات الطلبات، "
        "وحصر الوصول إلى المعرّفات في فريق خدمة العملاء.",
        pinned=True,
    )
    seeder.human(
        at(table_module, "table", second.id),
        officer,
        "Checked with the owner: rows are needed for **order disputes** only.\n\n"
        "- Ask for a retention period before the next review\n"
        "- Keep exports of this table out of the analytics workspace",
    )
    seeder.human(
        at(table_module, "source", source.id),
        officer,
        "مصدر الإنتاج الرئيسي لروابي. الاتصال للقراءة فقط، ويُعاد الفحص بعد كل تغيير في المخطط.",
    )
    seeder.drafted(at(table_module, "table", first.id), confirm_by=officer)
    seeder.drafted(at(table_module, "table", third.id))
    activities = (
        _rank_activities(risk.activities())
        if isinstance(risk, RiskExploreQuery) and activity_module is not None
        else []
    )
    if activities and activity_module is not None:
        seeder.human(
            at(activity_module, "activity", activities[0].id),
            officer,
            "يلزم تحديد مدة الاحتفاظ وطريقة الحذف قبل الاعتماد النهائي. طلبتُ من المالك "
            "إرفاق سياسة الحذف المعتمدة.",
        )
        seeder.drafted(at(activity_module, "activity", activities[0].id))
    else:
        domains = catalog.domains(source_id=source.id, viewer_roles=None)
        if domains:
            seeder.drafted(at(table_module, "domain", domains[0].id))
    return seeder.finish()
