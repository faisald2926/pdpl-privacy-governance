"""HTTP tests: streaming chat, history, feedback, retention, permissions, status, audit."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.audit import AuditEvent
from app.core.config import Settings
from app.core.contracts import CATALOG_QUERY, RISK_QUERY
from app.core.db import utcnow
from app.core.registry import ModuleRegistry
from app.core.settings_store import set_value
from app.modules.assistant import runtime, service
from app.modules.assistant.models import Conversation, Feedback, Message
from app.modules.assistant.tests.fakes import (
    BaseOnlyCatalog,
    FakeCatalog,
    FakeChatModel,
    FakeRisk,
    call,
    say,
)

BASE = "/api/m/assistant"
CSRF = {"X-Requested-With": "mizan"}
World = Callable[[dict[str, Any]], ModuleRegistry]


def login(client: TestClient, username: str) -> TestClient:
    from tests.conftest import login as platform_login

    result: TestClient = platform_login(client, username)
    return result


def events_of(body: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def ask(client: TestClient, message: str, **extra: Any) -> list[tuple[str, dict[str, Any]]]:
    response = client.post(f"{BASE}/chat", json={"message": message, **extra}, headers=CSRF)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    return events_of(response.text)


def done(events: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    final = [d for e, d in events if e == "done"]
    assert final, events
    message: dict[str, Any] = final[0]["message"]
    return message


def ai_on(session: Session) -> None:
    set_value(
        session,
        "platform",
        {"ai": {"provider": "ollama", "base_url": "http://127.0.0.1:9", "timeout_s": 30}},
    )
    session.commit()


@pytest.fixture
def fakes(capabilities: World) -> ModuleRegistry:
    return capabilities({CATALOG_QUERY: FakeCatalog, RISK_QUERY: FakeRisk})


@pytest.fixture
def officer(client: TestClient, make_user: Callable[..., Any], fakes: ModuleRegistry) -> TestClient:
    make_user("officer", "privacy_officer")
    return login(client, "officer")


# ---------------------------------------------------------------- chat
def test_chat_without_ai_answers_with_the_router_and_stores_masked_question(
    officer: TestClient, session: Session
) -> None:
    events = ask(officer, "Where do we keep national IDs? My ID is 1023456789.", locale="en")
    kinds = [e for e, _ in events]
    assert kinds[0] == "meta"
    assert "step" in kinds
    meta = events[0][1]
    assert meta["masked"] == ["national_id"]
    assert "1023456789" not in meta["question"]
    message = done(events)
    assert message["engine"] == "fallback"
    assert message["fallback_reason"] == "ai_disabled"
    assert "crm.customers.national_id" in message["content"]
    assert any(
        c["link"].startswith("/m/discovery/catalog?column_id=") for c in message["citations"]
    )
    stored = session.scalars(select(Message).order_by(Message.created_at)).all()
    assert all("1023456789" not in m.content for m in stored)
    assert stored[0].flags == ["masked:national_id"]


def test_chat_with_ai_streams_tool_steps_and_answer(officer: TestClient, session: Session) -> None:
    ai_on(session)
    model = FakeChatModel(
        [
            call("find_join_path", from_table="customers", to_table="orders"),
            say("crm.customers joins sales.orders on customer_id (a declared foreign key)."),
        ]
    )
    runtime.set_model_factory(lambda base_url, name: model)
    events = ask(officer, "How is the customers table connected to orders?", locale="en")
    steps = [d for e, d in events if e == "step"]
    assert steps[0] == {"index": 0, "tool": "find_join_path", "step": "joins", "status": "running"}
    assert steps[-1]["status"] == "done"
    assert any(e == "delta" for e, _ in events)
    message = done(events)
    assert message["engine"] == "ai"
    assert message["model"] == "qwen3:8b"
    links = [c["link"] for c in message["citations"]]
    assert "/m/discovery/map?path=t-cust,t-ord" in links
    assert message["steps"][0]["tool"] == "find_join_path"


def test_chat_falls_back_when_the_model_is_unreachable(
    officer: TestClient, session: Session
) -> None:
    ai_on(session)  # nothing listens on 127.0.0.1:9: the real Ollama client fails fast
    events = ask(officer, "Which activities send data outside the Kingdom?", locale="en")
    assert ("fallback", {"reason": "ai_unreachable"}) in events
    message = done(events)
    assert message["engine"] == "fallback"
    assert "Home delivery with live tracking" in message["content"]


def test_follow_up_questions_continue_the_conversation(officer: TestClient) -> None:
    first = ask(officer, "Which sources are registered?", locale="en")
    conversation_id = first[0][1]["conversation_id"]
    second = ask(officer, "What is waiting for review?", conversation_id=conversation_id)
    assert second[0][1]["conversation_id"] == conversation_id
    assert second[0][1]["new_conversation"] is False
    detail = officer.get(f"{BASE}/conversations/{conversation_id}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    listing = officer.get(f"{BASE}/conversations").json()
    assert listing[0]["id"] == conversation_id
    assert listing[0]["message_count"] == 4


def test_tools_follow_the_users_permissions(
    client: TestClient, make_user: Callable[..., Any], fakes: ModuleRegistry
) -> None:
    make_user("pm", "product_manager")  # Risk read, no Discovery read
    login(client, "pm")
    meta = client.get(f"{BASE}/meta").json()
    assert meta["discovery"] == {"available": False, "reason": "no_permission"}
    assert meta["risk"]["available"] is True
    message = done(ask(client, "Where do we keep national IDs?", locale="en"))
    assert "permission" in message["content"]
    assert message["citations"] == []


def test_provider_without_explore_extension_is_reported(
    client: TestClient, make_user: Callable[..., Any], capabilities: World
) -> None:
    capabilities({CATALOG_QUERY: BaseOnlyCatalog, RISK_QUERY: None})
    make_user("officer", "privacy_officer")
    login(client, "officer")
    meta = client.get(f"{BASE}/meta").json()
    assert meta["discovery"]["reason"] == "explore_missing"
    assert meta["risk"]["reason"] == "module_off"
    message = done(ask(client, "How does Mizan connect to our database?", locale="en"))
    assert message["citations"][0]["kind"] == "help"


def test_someone_elses_conversation_is_not_found(
    client: TestClient, make_user: Callable[..., Any], fakes: ModuleRegistry
) -> None:
    make_user("officer", "privacy_officer")
    make_user("steward", "data_steward")
    login(client, "officer")
    conversation_id = ask(client, "Which sources are registered?")[0][1]["conversation_id"]
    login(client, "steward")
    assert client.get(f"{BASE}/conversations/{conversation_id}").status_code == 404
    response = client.post(
        f"{BASE}/chat",
        json={"message": "and?", "conversation_id": conversation_id},
        headers=CSRF,
    )
    assert response.status_code == 404


def test_endpoints_need_the_assistant_permission(
    client: TestClient, make_user: Callable[..., Any]
) -> None:
    make_user("nobody")
    login(client, "nobody")
    assert client.get(f"{BASE}/meta").status_code == 403
    assert client.post(f"{BASE}/chat", json={"message": "hi"}, headers=CSRF).status_code == 403
    assert client.get(f"{BASE}/conversations").status_code == 403


# ---------------------------------------------------------------- feedback, deletion, audit
def test_feedback_delete_and_audit_without_text(officer: TestClient, session: Session) -> None:
    events = ask(officer, "Which sources are registered? email me at a@b.co", locale="en")
    conversation_id = events[0][1]["conversation_id"]
    answer_id = done(events)["id"]
    rated = officer.post(
        f"{BASE}/messages/{answer_id}/feedback",
        json={"rating": "down", "comment": "wrong count, call 0551234567"},
        headers=CSRF,
    )
    assert rated.status_code == 200
    assert rated.json()["rating"] == "down"
    feedback = session.scalars(select(Feedback)).one()
    assert feedback.comment is not None
    assert "0551234567" not in feedback.comment
    summary_forbidden = officer.get(f"{BASE}/feedback/summary")
    assert summary_forbidden.status_code == 403

    actions = [
        (a.action, a.summary)
        for a in session.scalars(
            select(AuditEvent).where(AuditEvent.module == "assistant").order_by(AuditEvent.seq)
        )
    ]
    assert [a for a, _ in actions] == [
        "assistant.conversation.started",
        "assistant.question.answered",
        "assistant.feedback.recorded",
    ]
    dumped = json.dumps([s for _, s in actions])
    # No question or answer text (tool names, such as list_sources, are recorded).
    assert "sources" not in dumped.replace('"tools"', "").replace("list_sources", "")
    assert "a@b.co" not in dumped
    assert "0551234567" not in dumped

    assert (
        officer.delete(f"{BASE}/conversations/{conversation_id}", headers=CSRF).status_code == 204
    )
    session.expire_all()
    assert session.scalars(select(Conversation)).all() == []
    kept = session.scalars(select(Feedback)).one()
    assert kept.comment is None
    assert kept.user_id is None
    assert kept.rating == "down"

    ask(officer, "Which sources are registered?")
    deleted = officer.delete(f"{BASE}/conversations", headers=CSRF)
    assert deleted.json() == {"deleted": 1}


def test_retention_purges_expired_conversations(
    officer: TestClient, session: Session, settings: Settings
) -> None:
    ask(officer, "Which sources are registered?")
    session.execute(update(Conversation).values(last_message_at=utcnow() - timedelta(days=31)))
    session.commit()
    assert officer.get(f"{BASE}/conversations").json() == []  # hidden at once
    counts = service.purge_expired(session, settings)
    session.commit()
    assert counts["conversations"] == 1
    assert session.scalars(select(Message)).all() == []


def test_settings_need_manage_permission(
    client: TestClient, make_user: Callable[..., Any], session: Session, settings: Settings
) -> None:
    make_user("root", "admin")
    login(client, "root")
    current = client.get(f"{BASE}/settings").json()
    assert current["retention_days"] is None
    assert current["effective_retention_days"] == settings.retention_days_samples
    updated = client.put(
        f"{BASE}/settings",
        json={"retention_days": 7, "max_steps": 4, "time_budget_s": 60},
        headers=CSRF,
    )
    assert updated.status_code == 200
    assert updated.json()["effective_retention_days"] == 7
    audit = session.scalars(
        select(AuditEvent).where(AuditEvent.action == "assistant.settings.updated")
    ).one()
    assert audit.summary["changed"] == ["max_steps", "retention_days", "time_budget_s"]


# ---------------------------------------------------------------- status, meta, help, suggestions
def test_status_is_degraded_never_broken_when_ai_is_off(officer: TestClient) -> None:
    modules = {m["key"]: m for m in officer.get("/api/platform/modules").json()}
    assistant = modules["assistant"]
    assert assistant["status"] == "degraded"
    assert assistant["reason"]["key"] == "assistant.status.ai_disabled"
    meta = officer.get(f"{BASE}/meta").json()
    assert meta["engine"] == "fallback"
    assert meta["model"] == runtime.DEFAULT_MODEL == "mizan-assistant-ft:4b-q4km"
    tasks = {t["key"] for t in officer.get("/api/ai/tasks").json()}
    assert "assistant.chat" in tasks


def test_status_without_any_source(
    client: TestClient, make_user: Callable[..., Any], capabilities: World
) -> None:
    capabilities({CATALOG_QUERY: None, RISK_QUERY: None})
    make_user("officer", "privacy_officer")
    login(client, "officer")
    modules = {m["key"]: m for m in client.get("/api/platform/modules").json()}
    assert modules["assistant"]["reason"]["key"] == "assistant.status.no_sources"


def test_suggestions_follow_the_page(officer: TestClient) -> None:
    table = officer.get(
        f"{BASE}/suggestions", params={"kind": "table", "id": "t-cust", "locale": "en"}
    )
    body = table.json()
    assert body["context"] == "crm.customers"
    assert all("crm.customers" in q for q in body["questions"])
    activity = officer.get(
        f"{BASE}/suggestions", params={"kind": "assessment", "id": "as-a-sms", "locale": "ar"}
    ).json()
    assert activity["context"] == "حملات التسويق بالرسائل النصية"
    general = officer.get(f"{BASE}/suggestions", params={"locale": "en"}).json()
    assert general["context"] == ""
    assert len(general["questions"]) == 4


def test_help_and_dashboard(officer: TestClient) -> None:
    topics = officer.get(f"{BASE}/help").json()
    assert {"key", "title", "body"} <= set(topics[0])
    ask(officer, "Which sources are registered?")
    dashboard = officer.get("/api/platform/dashboard").json()
    entry = next(m for m in dashboard["modules"] if m["key"] == "assistant")
    kpis = {k["key"]: k for k in entry["kpis"]}
    assert kpis["my_conversations"]["value"] == 1
    assert kpis["ai_share"]["value"] == 0
