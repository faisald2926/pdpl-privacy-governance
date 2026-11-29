"""Notes service: threads, listing, counts and every change, with permissions and audit.

Permissions (docs/api-platform.md, "Notes"):
* reading notes on an object needs the target's read permission, writing (add, edit, confirm
  an AI draft, pin, remove) its write permission; `notes.moderate` reads everything and may
  edit or remove anyone's note;
* a person edits and removes their own notes; an unconfirmed AI draft belongs to everyone who
  may write on the object; a confirmed AI draft belongs to whoever confirmed it;
* while a target is not active (module disabled or removed, kind no longer declared, object
  gone) its notes stay readable and nothing can change them.

Every change is recorded in the core audit chain (summaries: ids, kinds, lengths; never the
text) and in the note's own history (`core_note_revisions`).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, and_, false, func, not_, or_, select, true, tuple_
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core import audit
from app.core.ai.service import AiService
from app.core.db import utcnow
from app.core.errors import ApiError
from app.core.module_spec import NoteTargetSpec
from app.core.notes.drafting import DraftResult, draft_note
from app.core.notes.facts import FactsUnavailableError, gather_facts
from app.core.notes.models import Note, NoteRevision
from app.core.notes.refs import InvalidRefError, ObjectRef
from app.core.notes.targets import (
    REASON_OBJECT_MISSING,
    ResolvedTarget,
    TargetAccess,
    declared_targets,
    resolve_target,
    target_access,
)
from app.core.pagination import PageParams
from app.core.registry import ModuleRegistry
from app.core.security.principal import CurrentUser

MODERATE = "notes.moderate"
MAX_BODY = 8000
MAX_COUNT_REFS = 500
ENTITY = "note"


def parse_ref(value: str) -> ObjectRef:
    try:
        return ObjectRef.parse(value)
    except InvalidRefError as exc:
        raise ApiError(422, "notes_invalid_ref") from exc


def clean_body(body: str) -> str:
    text = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    text = "".join(ch for ch in text if ch in "\n\t" or ch >= " ")
    if not text:
        raise ApiError(422, "notes_body_empty")
    if len(text) > MAX_BODY:
        raise ApiError(422, "notes_body_too_long", {"max": MAX_BODY})
    return text


@dataclass(frozen=True)
class NoteFilters:
    ref: str | None = None
    module: str | None = None
    target_kind: str | None = None
    author: uuid.UUID | None = None
    kind: str | None = None  # note | ai_note
    unconfirmed: bool = False
    pinned: bool | None = None
    q: str | None = None


@dataclass(frozen=True)
class NoteRights:
    edit: bool
    delete: bool
    confirm: bool
    pin: bool


@dataclass(frozen=True)
class NoteView:
    note: Note
    access: TargetAccess
    resolved: ResolvedTarget
    rights: NoteRights

    @property
    def restricted(self) -> bool:
        return self.resolved.status == "hidden"

    @property
    def state_reason(self) -> str | None:
        if self.access.reason:
            return self.access.reason
        return REASON_OBJECT_MISSING if self.resolved.status == "missing" else None


@dataclass(frozen=True)
class ThreadView:
    ref: ObjectRef
    access: TargetAccess
    resolved: ResolvedTarget
    notes: list[NoteView]
    can_write: bool
    can_draft: bool

    @property
    def state_reason(self) -> str | None:
        if self.access.reason:
            return self.access.reason
        return REASON_OBJECT_MISSING if self.resolved.status == "missing" else None


@dataclass(frozen=True)
class NoteCounts:
    total: int = 0
    unconfirmed: int = 0
    pinned: int = 0


@dataclass(frozen=True)
class NotesPage:
    items: list[NoteView]
    total: int
    page: int
    page_size: int


def _actor_name(user: CurrentUser) -> str:
    return (user.display_name or user.username)[:100]


def _summary(note: Note, **extra: Any) -> dict[str, Any]:
    """Audit summary: what changed, never the text."""
    return {
        "target": note.target_ref,
        "kind": note.kind,
        "basis": note.basis,
        "length": len(note.body),
        **extra,
    }


class NotesService:
    """One per request (or job): caches target declarations and resolutions."""

    def __init__(
        self, session: Session, registry: ModuleRegistry, user: CurrentUser | None
    ) -> None:
        self.session = session
        self.registry = registry
        self.user = user
        self._access: dict[str, TargetAccess] = {}
        self._resolved: dict[str, ResolvedTarget] = {}

    # ------------------------------------------------------------------ permissions
    @property
    def moderator(self) -> bool:
        return self.user is not None and self.user.has(MODERATE)

    def _has(self, permission: str | None) -> bool:
        return self.user is not None and permission is not None and self.user.has(permission)

    def access(self, ref: ObjectRef) -> TargetAccess:
        key = str(ref)
        if key not in self._access:
            self._access[key] = target_access(self.session, self.registry, ref)
        return self._access[key]

    def resolve(self, ref: ObjectRef) -> ResolvedTarget:
        key = str(ref)
        if key not in self._resolved:
            self._resolved[key] = resolve_target(
                self.session, self.registry, self.access(ref), self.user
            )
        return self._resolved[key]

    def can_read(self, access: TargetAccess, note: Note | None = None) -> bool:
        if self.moderator:
            return True
        permission = access.spec.read_permission if access.spec else None
        if permission is None and note is not None:
            permission = note.read_permission
        return self._has(permission)

    def can_write(self, access: TargetAccess, resolved: ResolvedTarget | None = None) -> bool:
        if not access.active or access.spec is None:
            return False
        if resolved is not None and resolved.status in ("missing", "hidden"):
            return False
        return self._has(access.spec.write_permission)

    def _owner_id(self, note: Note) -> uuid.UUID | None:
        if note.kind == "ai_note":
            return note.confirmed_by_id  # None while unconfirmed: any writer may act on it
        return note.author_id

    def rights(self, note: Note, access: TargetAccess, resolved: ResolvedTarget) -> NoteRights:
        writable = self.can_write(access, resolved) and note.deleted_at is None
        if not writable or self.user is None:
            return NoteRights(False, False, False, False)
        unconfirmed = note.basis == "ai_suggested"
        owner = self._owner_id(note)
        own = unconfirmed or owner == self.user.id or self.moderator
        return NoteRights(edit=own, delete=own, confirm=unconfirmed, pin=True)

    def view(self, note: Note, *, resolve: bool = True) -> NoteView:
        ref = ObjectRef(note.target_module, note.target_kind, note.target_id)
        access = self.access(ref)
        resolved = self.resolve(ref) if resolve else ResolvedTarget("unknown")
        return NoteView(note, access, resolved, self.rights(note, access, resolved))

    # ------------------------------------------------------------------ reads
    def _readable(self) -> ColumnElement[bool]:
        """SQL filter: notes this user may read (by the targets' read permissions)."""
        if self.moderator:
            return true()
        if self.user is None:
            return false()
        declared = declared_targets(self.registry)
        pair = tuple_(Note.target_module, Note.target_kind)
        readable = [key for key, spec in declared.items() if self._has(spec.read_permission)]
        clauses: list[ColumnElement[bool]] = []
        if readable:
            clauses.append(pair.in_(readable))
        # Notes whose target is no longer declared: the permission snapshot decides.
        orphan: ColumnElement[bool] = Note.read_permission.in_(sorted(self.user.permissions))
        if declared:
            orphan = and_(orphan, not_(pair.in_(list(declared))))
        clauses.append(orphan)
        return or_(*clauses)

    def _live(self) -> Select[Note]:
        return select(Note).where(Note.deleted_at.is_(None), self._readable())

    def thread(self, ref: ObjectRef) -> ThreadView:
        access = self.access(ref)
        notes = list(
            self.session.scalars(
                select(Note)
                .where(Note.target_ref == str(ref), Note.deleted_at.is_(None))
                .order_by(Note.pinned.desc(), Note.created_at.desc())
            )
        )
        if not self.can_read(access, notes[0] if notes else None):
            if access.spec is None and not notes:
                raise ApiError(404, "notes_target_unknown", {"target": ref.target_type})
            raise ApiError(403, "forbidden", {"permission": self._read_permission(access)})
        resolved = self.resolve(ref)
        if resolved.status == "hidden":
            raise ApiError(404, "notes_target_not_found")
        views = [NoteView(n, access, resolved, self.rights(n, access, resolved)) for n in notes]
        can_write = self.can_write(access, resolved)
        return ThreadView(
            ref=ref,
            access=access,
            resolved=resolved,
            notes=views,
            can_write=can_write,
            can_draft=can_write and access.draftable,
        )

    def _read_permission(self, access: TargetAccess) -> str | None:
        return access.spec.read_permission if access.spec else None

    def search(self, filters: NoteFilters, params: PageParams) -> NotesPage:
        stmt = self._live()
        if filters.ref:
            stmt = stmt.where(Note.target_ref == filters.ref)
        if filters.module:
            stmt = stmt.where(Note.target_module == filters.module)
        if filters.target_kind:
            stmt = stmt.where(Note.target_kind == filters.target_kind)
        if filters.author:
            stmt = stmt.where(Note.author_id == filters.author)
        if filters.kind:
            stmt = stmt.where(Note.kind == filters.kind)
        if filters.unconfirmed:
            stmt = stmt.where(Note.basis == "ai_suggested")
        if filters.pinned is not None:
            stmt = stmt.where(Note.pinned.is_(filters.pinned))
        if filters.q:
            escaped = filters.q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
            stmt = stmt.where(Note.body.ilike(f"%{escaped}%", escape="\\"))
        order = (
            (Note.created_at.asc(),)
            if filters.unconfirmed
            else (Note.pinned.desc(), Note.last_activity_at.desc())
        )
        total = self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = self.session.scalars(
            stmt.order_by(*order, Note.id).limit(params.page_size).offset(params.offset)
        ).all()
        return NotesPage(
            items=[self.view(note) for note in rows],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )

    def counts(self, refs: Iterable[str]) -> dict[str, NoteCounts]:
        """Live-note counts per object, for the refs this user may read."""
        wanted: list[str] = []
        for raw in dict.fromkeys(refs):
            ref = parse_ref(raw)
            access = self.access(ref)
            if self.moderator or (access.spec and self._has(access.spec.read_permission)):
                wanted.append(str(ref))
        if len(wanted) > MAX_COUNT_REFS:
            raise ApiError(422, "notes_too_many_refs", {"max": MAX_COUNT_REFS})
        out = {ref: NoteCounts() for ref in wanted}
        if not wanted:
            return out
        rows = self.session.execute(
            select(
                Note.target_ref,
                func.count(),
                func.count().filter(Note.basis == "ai_suggested"),
                func.count().filter(Note.pinned.is_(True)),
            )
            .where(Note.target_ref.in_(wanted), Note.deleted_at.is_(None))
            .group_by(Note.target_ref)
        ).all()
        for target_ref, total, unconfirmed, pinned in rows:
            out[target_ref] = NoteCounts(total=total, unconfirmed=unconfirmed, pinned=pinned)
        return out

    def summary(self) -> dict[str, Any]:
        readable = self._live().subquery()
        row = self.session.execute(
            select(
                func.count(),
                func.count().filter(readable.c.basis == "ai_suggested"),
                func.count().filter(readable.c.pinned.is_(True)),
                func.count().filter(readable.c.author_id == (self.user.id if self.user else None)),
            ).select_from(readable)
        ).one()
        by_module = self.session.execute(
            select(readable.c.target_module, func.count())
            .group_by(readable.c.target_module)
            .order_by(readable.c.target_module)
        ).all()
        return {
            "total": row[0],
            "unconfirmed": row[1],
            "pinned": row[2],
            "mine": row[3],
            "by_module": [{"module": m, "count": c} for m, c in by_module],
        }

    def targets(self) -> list[dict[str, Any]]:
        """Every declared target with its state and what this user may do there."""
        out: list[dict[str, Any]] = []
        for (module, kind), spec in sorted(declared_targets(self.registry).items()):
            access = self.access(ObjectRef(module, kind, "_"))
            out.append(
                {
                    "module": module,
                    "kind": kind,
                    "state": "active" if access.active else "read_only",
                    "reason": access.reason,
                    "can_read": self.moderator or self._has(spec.read_permission),
                    "can_write": access.active and self._has(spec.write_permission),
                    "can_draft": access.active
                    and self._has(spec.write_permission)
                    and spec.draft_facts is not None,
                }
            )
        return out

    def history(self, note_id: uuid.UUID) -> list[NoteRevision]:
        note = self._get(note_id, include_deleted=True)
        return list(
            self.session.scalars(
                select(NoteRevision)
                .where(NoteRevision.note_id == note.id)
                .order_by(NoteRevision.at, NoteRevision.id)
            )
        )

    # ------------------------------------------------------------------ writes
    def _get(self, note_id: uuid.UUID, *, include_deleted: bool = False) -> Note:
        note = self.session.get(Note, note_id)
        if note is None or (note.deleted_at is not None and not include_deleted):
            raise ApiError(404, "notes_not_found")
        ref = ObjectRef(note.target_module, note.target_kind, note.target_id)
        if not self.can_read(self.access(ref), note):
            raise ApiError(404, "notes_not_found")
        return note

    def writable(self, ref: ObjectRef) -> tuple[TargetAccess, NoteTargetSpec, ResolvedTarget]:
        access = self.access(ref)
        if access.spec is None:
            if not access.module_installed:
                raise ApiError(409, "notes_target_read_only", {"reason": access.reason})
            raise ApiError(422, "notes_target_unknown", {"target": ref.target_type})
        if not self.can_read(access):
            raise ApiError(403, "forbidden", {"permission": access.spec.read_permission})
        if not access.active:
            raise ApiError(409, "notes_target_read_only", {"reason": access.reason})
        if not self._has(access.spec.write_permission):
            raise ApiError(403, "forbidden", {"permission": access.spec.write_permission})
        resolved = self.resolve(ref)
        if resolved.status in ("missing", "hidden"):
            raise ApiError(404, "notes_target_not_found")
        return access, access.spec, resolved

    def _revision(self, note: Note, action: str, *, body: bool = False) -> None:
        self.session.add(
            NoteRevision(
                note_id=note.id,
                at=utcnow(),
                actor_id=self.user.id if self.user else None,
                actor_name=_actor_name(self.user) if self.user else None,
                action=action,
                body=note.body if body else None,
                basis=note.basis,
            )
        )

    def _audit(self, action: str, note: Note, **extra: Any) -> None:
        audit.record(
            self.session,
            actor=self.user,
            action=f"notes.{action}",
            entity_type=ENTITY,
            entity_id=note.id,
            summary=_summary(note, **extra),
        )

    def _new_note(
        self, ref: ObjectRef, spec: NoteTargetSpec, resolved: ResolvedTarget, **fields: Any
    ) -> Note:
        now = utcnow()
        label = resolved.info.label.model_dump() if resolved.info else None
        note = Note(
            id=uuid.uuid4(),
            target_ref=str(ref),
            target_module=ref.module,
            target_kind=ref.kind,
            target_id=ref.object_id,
            target_label=label,
            read_permission=spec.read_permission,
            write_permission=spec.write_permission,
            author_id=self.user.id if self.user else None,
            author_name=_actor_name(self.user) if self.user else None,
            last_activity_at=now,
            created_at=now,
            updated_at=now,
            **fields,
        )
        self.session.add(note)
        self.session.flush()
        return note

    def create(self, ref: ObjectRef, body: str, *, pinned: bool = False) -> Note:
        _, spec, resolved = self.writable(ref)
        now = utcnow()
        note = self._new_note(
            ref,
            spec,
            resolved,
            kind="note",
            body=clean_body(body),
            pinned=pinned,
            pinned_at=now if pinned else None,
        )
        self._revision(note, "created", body=True)
        self._audit("created", note, pinned=pinned)
        return note

    def save_draft(self, ref: ObjectRef, result: DraftResult) -> Note:
        _, spec, resolved = self.writable(ref)
        note = self._new_note(
            ref,
            spec,
            resolved,
            kind="ai_note",
            body=result.body[:MAX_BODY],
            basis="ai_suggested",
            generator=result.generator,
            model=result.model,
            draft=result.meta(),
        )
        self._revision(note, "drafted", body=True)
        return note

    def draft(self, ref: ObjectRef, ai: AiService | None) -> tuple[Note, DraftResult]:
        """Draft an AI note on `ref` and store it unconfirmed (never auto-confirmed)."""
        _, spec, _ = self.writable(ref)
        if spec.draft_facts is None:
            raise ApiError(422, "notes_draft_unsupported", {"target": ref.target_type})
        facts = self.facts_for(ref, spec)
        result = draft_note(facts, ai)
        note = self.save_draft(ref, result)
        self._audit(
            "drafted",
            note,
            generator=result.generator,
            model=result.model,
            fallback_reason=result.fallback_reason,
            dropped=result.guard.dropped_total,
        )
        return note, result

    def facts_for(self, ref: ObjectRef, spec: NoteTargetSpec) -> Any:
        assert spec.draft_facts is not None  # noqa: S101 - checked by the callers
        roles = None if self.user is None else frozenset(self.user.roles)
        try:
            return gather_facts(
                spec.draft_facts,
                ref.object_id,
                lambda name: self.registry.capability(name, self.session),
                roles,
            )
        except FactsUnavailableError as exc:
            raise ApiError(409, "notes_facts_unavailable", {"reason": exc.code}) from exc

    def _changeable(self, note_id: uuid.UUID) -> tuple[Note, NoteRights]:
        note = self._get(note_id)
        ref = ObjectRef(note.target_module, note.target_kind, note.target_id)
        access = self.access(ref)
        if not access.active:
            raise ApiError(409, "notes_target_read_only", {"reason": access.reason})
        resolved = self.resolve(ref)
        if resolved.status == "missing":
            raise ApiError(409, "notes_target_read_only", {"reason": REASON_OBJECT_MISSING})
        rights = self.rights(note, access, resolved)
        return note, rights

    def edit(self, note_id: uuid.UUID, body: str) -> Note:
        """Edit the text. Editing an AI draft confirms it (a person has now written it)."""
        note, rights = self._changeable(note_id)
        if not rights.edit:
            raise ApiError(403, "notes_not_yours")
        text = clean_body(body)
        if note.basis == "ai_suggested":
            return self._confirm(note, text)
        changed = text != note.body
        if changed:
            now = utcnow()
            note.body = text
            note.edited_at = now
            note.last_activity_at = now
            self._revision(note, "edited", body=True)
            self.session.flush()
            self._audit("edited", note)
        return note

    def confirm(self, note_id: uuid.UUID, body: str | None = None) -> Note:
        note, rights = self._changeable(note_id)
        if not rights.confirm:
            raise ApiError(409, "notes_not_a_draft")
        return self._confirm(note, clean_body(body) if body is not None else None)

    def _confirm(self, note: Note, body: str | None) -> Note:
        assert self.user is not None  # noqa: S101 - only people confirm
        now = utcnow()
        edited = body is not None and body != note.body
        if edited and body is not None:
            note.body = body
            note.edited_at = now
        note.basis = "confirmed"
        note.confirmed_at = now
        note.confirmed_by_id = self.user.id
        note.confirmed_by_name = _actor_name(self.user)
        note.last_activity_at = now
        self._revision(note, "confirmed", body=True)
        self.session.flush()
        self._audit("confirmed", note, edited=edited, model=note.model, generator=note.generator)
        return note

    def set_pinned(self, note_id: uuid.UUID, pinned: bool) -> Note:
        note, rights = self._changeable(note_id)
        if not rights.pin:
            raise ApiError(403, "notes_not_yours")
        if note.pinned != pinned:
            now = utcnow()
            note.pinned = pinned
            note.pinned_at = now if pinned else None
            note.last_activity_at = now
            self._revision(note, "pinned" if pinned else "unpinned")
            self.session.flush()
            self._audit("pinned" if pinned else "unpinned", note)
        return note

    def delete(self, note_id: uuid.UUID) -> Note:
        """Soft delete (an unconfirmed AI draft is "discarded"); purged by the retention job."""
        note, rights = self._changeable(note_id)
        if not rights.delete:
            raise ApiError(403, "notes_not_yours")
        discarded = note.basis == "ai_suggested"
        now = utcnow()
        note.deleted_at = now
        note.deleted_by_name = _actor_name(self.user) if self.user else None
        note.last_activity_at = now
        self._revision(note, "discarded" if discarded else "deleted")
        self.session.flush()
        self._audit("discarded" if discarded else "deleted", note)
        return note
