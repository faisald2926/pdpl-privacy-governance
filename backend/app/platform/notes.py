"""Notes on module objects: threads, the filterable list, counts, changes and AI drafts.

Contract: docs/api-platform.md, "Notes". Permissions are the target's (see
`app.core.notes.service`); every endpoint needs a signed-in user and checks them per object.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from app.core.ai.service import ai_service
from app.core.dependencies import RegistryDep, SessionDep, SettingsDep
from app.core.i18n import LocalizedText
from app.core.notes import drafting as _drafting  # noqa: F401 - registers the notes.draft task
from app.core.notes.jobs import enqueue_bulk_draft
from app.core.notes.models import Note, NoteRevision
from app.core.notes.service import (
    MAX_BODY,
    MAX_COUNT_REFS,
    NoteFilters,
    NotesService,
    NoteView,
    ThreadView,
    parse_ref,
)
from app.core.notes.targets import ResolvedTarget, TargetAccess
from app.core.pagination import Page, PageQuery
from app.core.security.deps import CurrentUserDep

router = APIRouter(prefix="/notes", tags=["notes"])

TargetState = Literal["active", "read_only"]


class PersonOut(BaseModel):
    id: uuid.UUID | None
    name: str | None


class TargetOut(BaseModel):
    ref: str
    module: str
    kind: str
    id: str
    label: LocalizedText | None
    href: str | None
    state: TargetState
    reason: str | None
    restricted: bool = False

    @classmethod
    def of(
        cls,
        ref: str,
        access: TargetAccess,
        resolved: ResolvedTarget,
        reason: str | None,
        snapshot: dict[str, Any] | None = None,
    ) -> TargetOut:
        hidden = resolved.status == "hidden"
        info = resolved.info
        label = info.label if info and not hidden else None
        if label is None and snapshot and not hidden:
            label = LocalizedText.model_validate(snapshot)
        return cls(
            ref=ref,
            module=access.ref.module,
            kind=access.ref.kind,
            id=access.ref.object_id,
            label=label,
            href=info.href if info and not hidden else None,
            state="active" if reason is None else "read_only",
            reason=reason,
            restricted=hidden,
        )


class NoteRightsOut(BaseModel):
    edit: bool
    delete: bool
    confirm: bool
    pin: bool


class NoteOut(BaseModel):
    id: uuid.UUID
    ref: str
    target: TargetOut
    kind: Literal["note", "ai_note"]
    body: str
    basis: Literal["ai_suggested", "confirmed"] | None
    generator: Literal["model", "template"] | None
    model: str | None
    fallback_reason: str | None
    author: PersonOut | None
    created_at: datetime
    edited_at: datetime | None
    confirmed_at: datetime | None
    confirmed_by: PersonOut | None
    pinned: bool
    rights: NoteRightsOut

    @classmethod
    def of(cls, view: NoteView) -> NoteOut:
        note = view.note
        restricted = view.restricted
        draft = note.draft or {}
        return cls(
            id=note.id,
            ref=note.target_ref,
            target=TargetOut.of(
                note.target_ref, view.access, view.resolved, view.state_reason, note.target_label
            ),
            kind=note.kind,  # type: ignore[arg-type]
            body="" if restricted else note.body,
            basis=note.basis,  # type: ignore[arg-type]
            generator=note.generator,  # type: ignore[arg-type]
            model=note.model,
            fallback_reason=draft.get("fallback_reason"),
            author=PersonOut(id=note.author_id, name=note.author_name)
            if note.author_name
            else None,
            created_at=note.created_at,
            edited_at=note.edited_at,
            confirmed_at=note.confirmed_at,
            confirmed_by=PersonOut(id=note.confirmed_by_id, name=note.confirmed_by_name)
            if note.confirmed_at
            else None,
            pinned=note.pinned,
            rights=NoteRightsOut(**view.rights.__dict__),
        )


class ThreadOut(BaseModel):
    ref: str
    target: TargetOut
    can_write: bool
    can_draft: bool
    notes: list[NoteOut]

    @classmethod
    def of(cls, view: ThreadView) -> ThreadOut:
        return cls(
            ref=str(view.ref),
            target=TargetOut.of(
                str(view.ref),
                view.access,
                view.resolved,
                view.state_reason,
                view.notes[0].note.target_label if view.notes else None,
            ),
            can_write=view.can_write,
            can_draft=view.can_draft,
            notes=[NoteOut.of(n) for n in view.notes],
        )


class RevisionOut(BaseModel):
    at: datetime
    actor: PersonOut | None
    action: str
    body: str | None
    basis: str | None

    @classmethod
    def of(cls, revision: NoteRevision) -> RevisionOut:
        return cls(
            at=revision.at,
            actor=PersonOut(id=revision.actor_id, name=revision.actor_name)
            if revision.actor_name
            else None,
            action=revision.action,
            body=revision.body,
            basis=revision.basis,
        )


class CountsOut(BaseModel):
    total: int
    unconfirmed: int
    pinned: int


class CountsIn(BaseModel):
    refs: list[str] = Field(max_length=MAX_COUNT_REFS)


class CountsResponse(BaseModel):
    counts: dict[str, CountsOut]


class ModuleCount(BaseModel):
    module: str
    count: int


class SummaryOut(BaseModel):
    total: int
    unconfirmed: int
    pinned: int
    mine: int
    by_module: list[ModuleCount]


class TargetKindOut(BaseModel):
    module: str
    kind: str
    state: TargetState
    reason: str | None
    can_read: bool
    can_write: bool
    can_draft: bool


class NoteIn(BaseModel):
    ref: str = Field(max_length=240)
    body: str = Field(max_length=MAX_BODY + 200)
    pinned: bool = False


class EditIn(BaseModel):
    body: str = Field(max_length=MAX_BODY + 200)


class ConfirmIn(BaseModel):
    body: str | None = Field(default=None, max_length=MAX_BODY + 200)


class PinIn(BaseModel):
    pinned: bool


class DraftIn(BaseModel):
    ref: str = Field(max_length=240)


class GuardOut(BaseModel):
    checked: int
    dropped: dict[str, int]


class DraftInfoOut(BaseModel):
    generator: Literal["model", "template"]
    model: str | None
    fallback_reason: str | None
    guard: GuardOut
    latency_ms: int


class DraftOut(BaseModel):
    note: NoteOut
    draft: DraftInfoOut


class BulkDraftOut(BaseModel):
    job_id: uuid.UUID


def _note_out(service: NotesService, note: Note) -> NoteOut:
    return NoteOut.of(service.view(note))


# ------------------------------------------------------------------ reads


@router.get("")
def list_notes(
    user: CurrentUserDep,
    session: SessionDep,
    registry: RegistryDep,
    page: PageQuery,
    ref: str | None = None,
    module: str | None = Query(default=None, max_length=64),
    target_kind: str | None = Query(default=None, max_length=32),
    author: Literal["me"] | uuid.UUID | None = None,
    kind: Literal["note", "ai_note"] | None = None,
    unconfirmed: bool = False,
    pinned: bool | None = None,
    q: str | None = Query(default=None, max_length=200),
) -> Page[NoteOut]:
    """Notes the caller may read, newest activity first (the AI queue oldest first)."""
    service = NotesService(session, registry, user)
    filters = NoteFilters(
        ref=str(parse_ref(ref)) if ref else None,
        module=module,
        target_kind=target_kind,
        author=user.id if author == "me" else author if isinstance(author, uuid.UUID) else None,
        kind=kind,
        unconfirmed=unconfirmed,
        pinned=pinned,
        q=q.strip() if q and q.strip() else None,
    )
    result = service.search(filters, page)
    return Page[NoteOut](
        items=[NoteOut.of(v) for v in result.items],
        total=result.total,
        page=result.page,
        page_size=result.page_size,
    )


@router.get("/summary")
def notes_summary(user: CurrentUserDep, session: SessionDep, registry: RegistryDep) -> SummaryOut:
    return SummaryOut.model_validate(NotesService(session, registry, user).summary())


@router.get("/targets")
def note_targets(
    user: CurrentUserDep, session: SessionDep, registry: RegistryDep
) -> list[TargetKindOut]:
    """Declared note targets, their state and what the caller may do there."""
    return [
        TargetKindOut.model_validate(t) for t in NotesService(session, registry, user).targets()
    ]


@router.post("/counts")
def note_counts(
    body: CountsIn, user: CurrentUserDep, session: SessionDep, registry: RegistryDep
) -> CountsResponse:
    """Live-note counts per object for badges (refs the caller may not read are left out)."""
    counts = NotesService(session, registry, user).counts(body.refs)
    return CountsResponse(
        counts={ref: CountsOut(**c.__dict__) for ref, c in counts.items()},
    )


@router.get("/thread")
def note_thread(
    user: CurrentUserDep,
    session: SessionDep,
    registry: RegistryDep,
    ref: str = Query(max_length=240),
) -> ThreadOut:
    """All live notes of one object (pinned first, then newest), and what the caller may do."""
    return ThreadOut.of(NotesService(session, registry, user).thread(parse_ref(ref)))


@router.get("/{note_id}/history")
def note_history(
    note_id: uuid.UUID, user: CurrentUserDep, session: SessionDep, registry: RegistryDep
) -> list[RevisionOut]:
    return [RevisionOut.of(r) for r in NotesService(session, registry, user).history(note_id)]


# ------------------------------------------------------------------ changes


@router.post("", status_code=201)
def create_note(
    body: NoteIn, user: CurrentUserDep, session: SessionDep, registry: RegistryDep
) -> NoteOut:
    service = NotesService(session, registry, user)
    note = service.create(parse_ref(body.ref), body.body, pinned=body.pinned)
    out = _note_out(service, note)
    session.commit()
    return out


@router.patch("/{note_id}")
def edit_note(
    note_id: uuid.UUID,
    body: EditIn,
    user: CurrentUserDep,
    session: SessionDep,
    registry: RegistryDep,
) -> NoteOut:
    """Edit the text; editing an AI draft also confirms it."""
    service = NotesService(session, registry, user)
    note = service.edit(note_id, body.body)
    out = _note_out(service, note)
    session.commit()
    return out


@router.post("/{note_id}/confirm")
def confirm_note(
    note_id: uuid.UUID,
    body: ConfirmIn,
    user: CurrentUserDep,
    session: SessionDep,
    registry: RegistryDep,
) -> NoteOut:
    service = NotesService(session, registry, user)
    note = service.confirm(note_id, body.body)
    out = _note_out(service, note)
    session.commit()
    return out


@router.post("/{note_id}/pin")
def pin_note(
    note_id: uuid.UUID,
    body: PinIn,
    user: CurrentUserDep,
    session: SessionDep,
    registry: RegistryDep,
) -> NoteOut:
    service = NotesService(session, registry, user)
    note = service.set_pinned(note_id, body.pinned)
    out = _note_out(service, note)
    session.commit()
    return out


@router.delete("/{note_id}", status_code=204)
def delete_note(
    note_id: uuid.UUID, user: CurrentUserDep, session: SessionDep, registry: RegistryDep
) -> Response:
    """Remove a note (discard an AI draft); purged later by the retention job."""
    NotesService(session, registry, user).delete(note_id)
    session.commit()
    return Response(status_code=204)


@router.post("/draft", status_code=201)
def draft_ai_note(
    body: DraftIn,
    user: CurrentUserDep,
    session: SessionDep,
    registry: RegistryDep,
    settings: SettingsDep,
) -> DraftOut:
    """Draft a note with the local model (or the template when AI is off); stored unconfirmed."""
    service = NotesService(session, registry, user)
    note, result = service.draft(parse_ref(body.ref), ai_service(session, settings))
    out = DraftOut(
        note=_note_out(service, note),
        draft=DraftInfoOut(
            generator=result.generator,
            model=result.model,
            fallback_reason=result.fallback_reason,
            guard=GuardOut.model_validate(result.guard.as_dict()),
            latency_ms=result.latency_ms,
        ),
    )
    session.commit()
    return out


@router.post("/draft-bulk", status_code=202)
def draft_bulk(
    body: DraftIn, user: CurrentUserDep, session: SessionDep, registry: RegistryDep
) -> BulkDraftOut:
    """Queue AI drafts for every table of a source (`<module>:source:<id>`); poll /jobs/{id}."""
    job = enqueue_bulk_draft(NotesService(session, registry, user), parse_ref(body.ref))
    session.commit()
    return BulkDraftOut(job_id=job.id)
