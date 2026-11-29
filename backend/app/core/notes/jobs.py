"""Background job `notes.draft_bulk`: draft an AI note for every table of a source.

Runs as the person who asked (their id, name, roles and permissions are in the payload, so
visibility and permissions are the same as in the UI). Tables that already have an
unconfirmed draft are skipped. Drafts are never confirmed automatically. One audit event
summarises the run (the audit chain lock is held until commit, so not one per table).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.ai.service import ai_service
from app.core.config import Settings
from app.core.contracts.catalog import CATALOG_QUERY, CatalogExploreQuery
from app.core.errors import ApiError
from app.core.jobs import Job, JobContext, JobError, JobHandler, enqueue
from app.core.notes.drafting import draft_note
from app.core.notes.models import Note
from app.core.notes.refs import ObjectRef
from app.core.notes.service import NotesService
from app.core.registry import ModuleRegistry
from app.core.security.principal import CurrentUser

BULK_JOB = "notes.draft_bulk"
MAX_TABLES = 100


def enqueue_bulk_draft(service: NotesService, source: ObjectRef) -> Job:
    """Check the request like a single draft, then queue the job (caller commits)."""
    user = service.user
    if user is None:
        raise ApiError(403, "forbidden")
    access, spec, _ = service.writable(source)  # the same checks as a single draft
    if spec.draft_facts != "catalog.source":
        raise ApiError(422, "notes_bulk_unsupported", {"target": source.target_type})
    table_spec = service.registry.get(source.module)
    if table_spec is None or "table" not in table_spec.note_targets:
        raise ApiError(422, "notes_bulk_unsupported", {"target": source.target_type})
    job = enqueue(
        service.session,
        BULK_JOB,
        {
            "source": str(source),
            "user": {
                "id": str(user.id),
                "username": user.username,
                "display_name": user.display_name,
                "roles": sorted(user.roles),
                "permissions": sorted(user.permissions),
                "locale": user.locale,
            },
        },
        max_attempts=2,
        created_by=user.id,
    )
    audit.record(
        service.session,
        actor=user,
        action="notes.bulk_draft_requested",
        entity_type="note_target",
        entity_id=str(source),
        summary={"job_id": str(job.id), "access": access.reason or "active"},
    )
    return job


def _user(payload: dict[str, Any]) -> CurrentUser:
    raw = payload["user"]
    return CurrentUser(
        id=uuid.UUID(raw["id"]),
        username=raw["username"],
        display_name=raw["display_name"],
        roles=frozenset(raw["roles"]),
        permissions=frozenset(raw["permissions"]),
        locale="en" if raw.get("locale") == "en" else "ar",
    )


def make_bulk_draft_handler(settings: Settings, registry: ModuleRegistry) -> JobHandler:
    def run(session: Session, context: JobContext) -> dict[str, Any]:
        user = _user(context.payload)
        source = ObjectRef.parse(context.payload["source"])
        service = NotesService(session, registry, user)
        catalog = registry.capability(CATALOG_QUERY, session)
        if not isinstance(catalog, CatalogExploreQuery):
            raise JobError("notes_facts_unavailable", {"reason": "capability_missing"})
        tables = catalog.tables(source_id=source.object_id, viewer_roles=frozenset(user.roles))
        tables = tables[:MAX_TABLES]
        refs = [ObjectRef(source.module, "table", t.id) for t in tables]
        open_drafts = set(
            session.scalars(
                select(Note.target_ref).where(
                    Note.target_ref.in_([str(r) for r in refs]),
                    Note.basis == "ai_suggested",
                    Note.deleted_at.is_(None),
                )
            )
        )
        ai = ai_service(session, settings)
        drafted: list[str] = []
        generators = {"model": 0, "template": 0}
        skipped = failed = 0
        for index, ref in enumerate(refs):
            if str(ref) in open_drafts:
                skipped += 1
                continue
            try:
                _, spec, _ = service.writable(ref)
                facts = service.facts_for(ref, spec)
            except ApiError:
                failed += 1
                continue
            result = draft_note(facts, ai)
            note = service.save_draft(ref, result)
            drafted.append(str(note.id))
            generators[result.generator] += 1
            context.set_progress((index + 1) / max(len(refs), 1))
        summary = {
            "source": str(source),
            "tables": len(refs),
            "drafted": len(drafted),
            "skipped_open_draft": skipped,
            "failed": failed,
            "by_model": generators["model"],
            "by_template": generators["template"],
        }
        audit.record(
            session,
            actor=user,
            action="notes.bulk_drafted",
            entity_type="note_target",
            entity_id=str(source),
            summary={**summary, "note_ids": drafted},
        )
        return summary

    return run
