"""Notes API: threads, permissions, AI drafts, confirm/edit/pin/delete, counts, audit, states."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.service import AiService
from app.core.notes.models import Note, NoteRevision
from app.core.registry import ModuleRegistry
from app.main import create_app
from tests.conftest import CSRF, login
from tests.notes import fakes
from tests.notes.conftest import Clients

TABLE = f"catalogx:table:{fakes.CUSTOMERS}"
ORDERS = f"catalogx:table:{fakes.ORDERS}"
VAULT = f"catalogx:table:{fakes.VAULT}"
SOURCE = f"catalogx:source:{fakes.PUBLIC}"
ACTIVITY = f"riskx:activity:{fakes.ACTIVITY.id}"


def _note(
    client: TestClient, ref: str, body: str = "Checked with the owner.", **extra: Any
) -> dict[str, Any]:
    response = client.post("/api/notes", json={"ref": ref, "body": body, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def _actions(client: TestClient) -> list[str]:
    items = client.get("/api/audit", params={"page_size": 100}).json()["items"]
    return [i["action"] for i in items if i["action"].startswith("notes.")]


def test_add_and_read_a_thread(client_for: Clients) -> None:
    steward = client_for("steward")
    created = _note(steward, TABLE, "  **Owner:** Data Office\r\n- keep for 2 years  ", pinned=True)
    assert created["kind"] == "note"
    assert created["basis"] is None
    assert created["body"] == "**Owner:** Data Office\n- keep for 2 years"
    assert created["pinned"] is True
    assert created["author"]["name"] == "Steward"
    assert created["target"] == {
        "ref": TABLE,
        "module": "catalogx",
        "kind": "table",
        "id": fakes.CUSTOMERS,
        "label": {"en": "customers · Rawabi Retail", "ar": "customers · Rawabi Retail"},
        "href": f"/m/catalogx/tables?focus={fakes.CUSTOMERS}",
        "state": "active",
        "reason": None,
        "restricted": False,
    }
    assert created["rights"] == {"edit": True, "delete": True, "confirm": False, "pin": True}
    _note(steward, TABLE, "Second note.")

    thread = steward.get("/api/notes/thread", params={"ref": TABLE}).json()
    assert thread["can_write"] is True
    assert thread["can_draft"] is True
    assert [n["pinned"] for n in thread["notes"]] == [True, False]  # pinned first


def test_permissions_follow_the_target(client_for: Clients) -> None:
    steward = client_for("steward")
    note = _note(steward, TABLE)
    auditor = client_for("auditor")
    thread = auditor.get("/api/notes/thread", params={"ref": TABLE}).json()
    assert thread["can_write"] is False
    assert thread["notes"][0]["rights"] == {
        "edit": False,
        "delete": False,
        "confirm": False,
        "pin": False,
    }
    denied = auditor.post("/api/notes", json={"ref": TABLE, "body": "x"})
    assert denied.status_code == 403
    assert denied.json()["error"]["params"] == {"permission": "catalogx.review"}
    # The product manager may not read catalog notes at all.
    pm = client_for("pm")
    assert pm.get("/api/notes/thread", params={"ref": TABLE}).status_code == 403
    assert pm.patch(f"/api/notes/{note['id']}", json={"body": "y"}).status_code == 404
    assert pm.get("/api/notes").json()["total"] == 0
    # ...but writes on activities.
    assert _note(pm, ACTIVITY)["target"]["label"] == {
        "en": "Loyalty programme",
        "ar": "برنامج الولاء",
    }


def test_only_the_author_or_a_moderator_changes_a_note(client_for: Clients) -> None:
    steward = client_for("steward")
    note = _note(steward, TABLE, "Mine.")
    officer = client_for("officer")  # privacy officer: notes.moderate by default
    other = client_for("admin")
    assert steward.patch(f"/api/notes/{note['id']}", json={"body": "Mine, edited."}).json()[
        "edited_at"
    ]
    assert officer.post(f"/api/notes/{note['id']}/pin", json={"pinned": True}).json()["pinned"]
    edited = officer.patch(f"/api/notes/{note['id']}", json={"body": "Moderated."})
    assert edited.status_code == 200
    assert other.delete(f"/api/notes/{note['id']}").status_code == 204  # admin holds everything
    assert steward.get("/api/notes/thread", params={"ref": TABLE}).json()["notes"] == []
    history = officer.get(f"/api/notes/{note['id']}/history").json()
    assert [h["action"] for h in history] == ["created", "edited", "pinned", "edited", "deleted"]
    assert history[0]["body"] == "Mine."


def test_strangers_cannot_edit(client_for: Clients, person: Any, notes_app: Any) -> None:
    steward = client_for("steward")
    note = _note(steward, TABLE, "Mine.")
    person("steward2", "data_steward")
    second = login(TestClient(notes_app, headers=CSRF), "steward2")
    response = second.patch(f"/api/notes/{note['id']}", json={"body": "Not mine."})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "notes_not_yours"
    assert second.delete(f"/api/notes/{note['id']}").status_code == 403


def test_ai_draft_with_ai_off_is_a_marked_template_suggestion(client_for: Clients) -> None:
    steward = client_for("steward")
    response = steward.post("/api/notes/draft", json={"ref": TABLE})
    assert response.status_code == 201, response.text
    out = response.json()
    assert out["draft"]["generator"] == "template"
    assert out["draft"]["fallback_reason"] == "ai_disabled"
    note = out["note"]
    assert (note["kind"], note["basis"], note["generator"]) == (
        "ai_note",
        "ai_suggested",
        "template",
    )
    assert note["rights"]["confirm"] is True
    assert "**What it holds**" in note["body"]
    queue = steward.get("/api/notes", params={"unconfirmed": True}).json()
    assert [n["id"] for n in queue["items"]] == [note["id"]]

    confirmed = steward.post(f"/api/notes/{note['id']}/confirm", json={}).json()
    assert confirmed["basis"] == "confirmed"
    assert confirmed["confirmed_by"]["name"] == "Steward"
    assert steward.get("/api/notes", params={"unconfirmed": True}).json()["total"] == 0
    again = steward.post(f"/api/notes/{note['id']}/confirm", json={})
    assert again.json()["error"]["code"] == "notes_not_a_draft"


def test_model_draft_and_edit_confirms(
    client_for: Clients, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = fakes.ScriptedProvider(fakes.GOOD_ANSWER)
    monkeypatch.setattr(
        "app.platform.notes.ai_service",
        lambda _s, _st: AiService(provider, models={"notes.draft": "qwen3:8b"}, timeout_s=5),
    )
    steward = client_for("steward")
    out = steward.post("/api/notes/draft", json={"ref": TABLE}).json()
    assert out["draft"]["generator"] == "model"
    assert out["draft"]["model"] == "qwen3:8b"
    assert out["draft"]["guard"]["dropped"] == {"unsupported_name": 1}
    note = out["note"]
    assert note["model"] == "qwen3:8b"
    assert "payments_archive" not in note["body"]
    edited = steward.patch(f"/api/notes/{note['id']}", json={"body": "My own words now."}).json()
    assert edited["basis"] == "confirmed"
    assert edited["body"] == "My own words now."
    assert edited["edited_at"]
    actions = _actions(client_for("admin"))
    assert actions[:2] == ["notes.confirmed", "notes.drafted"]


def test_unconfirmed_drafts_belong_to_every_writer(client_for: Clients) -> None:
    steward = client_for("steward")
    officer = client_for("officer")
    note = steward.post("/api/notes/draft", json={"ref": ORDERS}).json()["note"]
    discarded = officer.delete(f"/api/notes/{note['id']}")
    assert discarded.status_code == 204
    assert "notes.discarded" in _actions(officer)


def test_draft_needs_a_draftable_target_and_facts(client_for: Clients) -> None:
    steward = client_for("steward")
    column = f"catalogx:column:{fakes.COLUMNS[fakes.CUSTOMERS][1].id}"
    assert _note(steward, column)["target"]["label"]["en"].startswith("customers.national_id")
    response = steward.post("/api/notes/draft", json={"ref": column})
    assert response.json()["error"]["code"] == "notes_draft_unsupported"
    missing = steward.post("/api/notes/draft", json={"ref": "catalogx:table:nope"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "notes_target_not_found"
    bad = steward.post("/api/notes", json={"ref": "not a ref", "body": "x"})
    assert bad.json()["error"]["code"] == "notes_invalid_ref"
    unknown = steward.post("/api/notes", json={"ref": "catalogx:widget:1", "body": "x"})
    assert unknown.json()["error"]["code"] == "notes_target_unknown"
    empty = steward.post("/api/notes", json={"ref": TABLE, "body": "   "})
    assert empty.json()["error"]["code"] == "notes_body_empty"


def test_restricted_sources_hide_their_notes(client_for: Clients) -> None:
    officer = client_for("officer")  # may see the HR Vault source
    _note(officer, VAULT, "Salary data: keep access to HR only.")
    steward = client_for("steward")  # may not
    assert steward.get("/api/notes/thread", params={"ref": VAULT}).status_code == 404
    listed = steward.get("/api/notes").json()["items"]
    assert len(listed) == 1
    assert listed[0]["body"] == ""
    assert listed[0]["target"]["restricted"] is True
    assert listed[0]["target"]["label"] is None
    assert officer.get("/api/notes").json()["items"][0]["body"].startswith("Salary")


def test_counts_summary_and_filters(client_for: Clients) -> None:
    steward = client_for("steward")
    _note(steward, TABLE, "One.", pinned=True)
    _note(steward, TABLE, "Two.")
    steward.post("/api/notes/draft", json={"ref": TABLE})
    _note(steward, ORDERS, "Orders note about delivery.")
    counts = steward.post(
        "/api/notes/counts", json={"refs": [TABLE, ORDERS, SOURCE, ACTIVITY]}
    ).json()["counts"]
    assert counts[TABLE] == {"total": 3, "unconfirmed": 1, "pinned": 1}
    assert counts[ORDERS] == {"total": 1, "unconfirmed": 0, "pinned": 0}
    assert counts[SOURCE] == {"total": 0, "unconfirmed": 0, "pinned": 0}
    assert ACTIVITY not in counts  # the steward may not read risk notes
    summary = steward.get("/api/notes/summary").json()
    assert summary == {
        "total": 4,
        "unconfirmed": 1,
        "pinned": 1,
        "mine": 4,
        "by_module": [{"module": "catalogx", "count": 4}],
    }
    assert steward.get("/api/notes", params={"q": "delivery"}).json()["total"] == 1
    assert steward.get("/api/notes", params={"q": "100%"}).json()["total"] == 0
    assert steward.get("/api/notes", params={"ref": ORDERS}).json()["total"] == 1
    assert steward.get("/api/notes", params={"author": "me", "kind": "note"}).json()["total"] == 3
    assert steward.get("/api/notes", params={"pinned": True}).json()["total"] == 1
    targets = {(t["module"], t["kind"]): t for t in steward.get("/api/notes/targets").json()}
    assert targets[("catalogx", "table")]["can_draft"] is True
    assert targets[("catalogx", "column")]["can_draft"] is False
    assert targets[("riskx", "activity")]["can_read"] is False


def test_every_change_is_audited_without_the_text(client_for: Clients) -> None:
    steward = client_for("steward")
    note = _note(steward, TABLE, "Secret-ish wording.")
    steward.patch(f"/api/notes/{note['id']}", json={"body": "Changed wording."})
    steward.post(f"/api/notes/{note['id']}/pin", json={"pinned": True})
    steward.post(f"/api/notes/{note['id']}/pin", json={"pinned": False})
    steward.delete(f"/api/notes/{note['id']}")
    admin = client_for("admin")
    items = admin.get("/api/audit", params={"page_size": 100}).json()["items"]
    notes_items = [i for i in items if i["action"].startswith("notes.")]
    assert [i["action"] for i in notes_items] == [
        "notes.deleted",
        "notes.unpinned",
        "notes.pinned",
        "notes.edited",
        "notes.created",
    ]
    assert all("wording" not in str(i["summary"]) for i in notes_items)
    assert notes_items[-1]["summary"]["target"] == TABLE
    assert admin.get("/api/audit/verify").json()["valid"] is True


def test_disabled_module_keeps_notes_read_only(
    client_for: Clients, notes_registry: ModuleRegistry, notes_world: Session
) -> None:
    steward = client_for("steward")
    note = _note(steward, TABLE)
    notes_registry.set_enabled(notes_world, "catalogx", False, updated_by=None)
    notes_world.commit()
    thread = steward.get("/api/notes/thread", params={"ref": TABLE}).json()
    assert thread["target"]["state"] == "read_only"
    assert thread["target"]["reason"] == "notes.target.module_disabled"
    assert thread["target"]["label"]["en"] == "customers · Rawabi Retail"  # snapshot
    assert thread["can_write"] is False
    assert thread["notes"][0]["body"] == "Checked with the owner."
    blocked = steward.patch(f"/api/notes/{note['id']}", json={"body": "z"})
    assert blocked.status_code == 409
    assert blocked.json()["error"]["params"] == {"reason": "notes.target.module_disabled"}
    assert steward.post("/api/notes", json={"ref": TABLE, "body": "z"}).status_code == 409


def test_removed_module_notes_stay_readable(
    client_for: Clients, notes_world: Session, settings: Any, clean_db: Any
) -> None:
    pm = client_for("pm")
    _note(pm, ACTIVITY, "Retention still open.")
    # The risk module is removed (its folder deleted): only the catalog module is left.
    app = create_app(settings, registry=ModuleRegistry([fakes.CATALOG_MODULE]), db=clean_db)
    client = login(TestClient(app, headers=CSRF), "pm")
    listed = client.get("/api/notes").json()["items"]
    assert [n["body"] for n in listed] == ["Retention still open."]
    target = listed[0]["target"]
    assert (target["state"], target["reason"]) == ("read_only", "notes.target.module_missing")
    assert target["label"]["ar"] == "برنامج الولاء"
    assert client.post("/api/notes", json={"ref": ACTIVITY, "body": "x"}).status_code == 409


def test_bulk_draft_job_drafts_every_table_once(
    client_for: Clients,
    notes_world: Session,
    notes_registry: ModuleRegistry,
    settings: Any,
) -> None:
    from app.core.jobs import Job, JobContext
    from app.core.notes.jobs import BULK_JOB, make_bulk_draft_handler

    steward = client_for("steward")
    steward.post("/api/notes/draft", json={"ref": TABLE})  # already has an open draft
    response = steward.post("/api/notes/draft-bulk", json={"ref": SOURCE})
    assert response.status_code == 202
    job = notes_world.get_one(Job, response.json()["job_id"])
    assert job.kind == BULK_JOB
    handler = make_bulk_draft_handler(settings, notes_registry)
    progress: list[float] = []
    result = handler(
        notes_world,
        JobContext(
            id=job.id, kind=job.kind, payload=job.payload, attempt=1, _report=progress.append
        ),
    )
    notes_world.commit()
    assert result == {
        "source": SOURCE,
        "tables": 3,
        "drafted": 2,
        "skipped_open_draft": 1,
        "failed": 0,
        "by_model": 0,
        "by_template": 2,
    }
    drafts = notes_world.scalars(select(Note).where(Note.basis == "ai_suggested")).all()
    assert len(drafts) == 3  # never confirmed automatically
    assert {"notes.bulk_draft_requested", "notes.bulk_drafted"} <= set(
        _actions(client_for("admin"))
    )
    bad = steward.post("/api/notes/draft-bulk", json={"ref": TABLE})
    assert bad.json()["error"]["code"] == "notes_bulk_unsupported"


def test_retention_expires_then_purges(notes_world: Session, client_for: Clients) -> None:
    from datetime import timedelta

    from app.core.db import utcnow
    from app.core.notes.retention import purge_notes
    from app.core.settings_store import RetentionSettings

    steward = client_for("steward")
    old = _note(steward, TABLE, "Old.")
    fresh = _note(steward, TABLE, "Fresh.")
    gone = _note(steward, ORDERS, "Removed long ago.")
    steward.delete(f"/api/notes/{gone['id']}")
    now = utcnow()
    notes_world.get_one(Note, old["id"]).last_activity_at = now - timedelta(days=400)
    notes_world.get_one(Note, gone["id"]).deleted_at = now - timedelta(days=40)
    notes_world.commit()
    policy = RetentionSettings(
        samples_days=30, audit_days=365, notes_days=365, notes_deleted_days=30
    )
    assert purge_notes(notes_world, policy, now) == {"notes_expired": 1, "notes_purged": 1}
    notes_world.commit()
    assert notes_world.get(Note, gone["id"]) is None
    assert (
        notes_world.scalars(
            select(NoteRevision.action).where(NoteRevision.note_id == old["id"])
        ).all()[-1]
        == "expired"
    )
    assert notes_world.get_one(Note, fresh["id"]).deleted_at is None


def test_notes_draft_is_listed_as_a_core_ai_task(client_for: Clients) -> None:
    tasks = client_for("auditor").get("/api/ai/tasks").json()
    assert any(t["key"] == "notes.draft" and t["module"] == "notes" for t in tasks)
