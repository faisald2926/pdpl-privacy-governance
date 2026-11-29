"""Health, info, settings, AI status, audit browsing/verification and jobs."""

from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.ai.providers import OllamaProvider
from app.core.config import Settings
from app.core.db import Database
from app.core.jobs import enqueue
from app.platform import ai as ai_router
from tests.conftest import CSRF, UserFactory, fake_app, login


def test_health_and_info(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "db": True, "ai": False}  # AI provider is "none"
    info = client.get("/api/platform/info").json()
    assert info["name"] == {"en": "Athar", "ar": "أثر"}
    assert set(info) == {"name", "version", "environment"}
    assert info["environment"] == "test"


def test_settings_round_trip(admin_client: TestClient) -> None:
    current = admin_client.get("/api/platform/settings").json()
    assert set(current) == {"ai", "retention", "locale_default"}
    assert set(current["ai"]) == {"provider", "base_url", "timeout_s", "models"}
    assert set(current["retention"]) == {
        "samples_days",
        "audit_days",
        "notes_days",
        "notes_deleted_days",
    }
    current["retention"]["samples_days"] = 14
    current["locale_default"] = "en"
    saved = admin_client.put("/api/platform/settings", json=current)
    assert saved.status_code == 200
    assert admin_client.get("/api/platform/settings").json() == current
    entry = admin_client.get("/api/audit", params={"action": "platform.settings"}).json()["items"][
        0
    ]
    assert entry["summary"] == {"changed": ["locale_default", "retention.samples_days"]}


def test_settings_validation(admin_client: TestClient) -> None:
    current = admin_client.get("/api/platform/settings").json()
    unknown = {**current, "ai": {**current["ai"], "models": {"nope.task": "qwen3:8b"}}}
    response = admin_client.put("/api/platform/settings", json=unknown)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "unknown_ai_task")
    bad_url = {**current, "ai": {**current["ai"], "base_url": "ftp://x"}}
    assert admin_client.put("/api/platform/settings", json=bad_url).status_code == 422


def test_settings_read_for_all_write_for_admins(client: TestClient, make_user: UserFactory) -> None:
    make_user("aud", "auditor")
    login(client, "aud")
    current = client.get("/api/platform/settings")
    assert current.status_code == 200
    assert client.put("/api/platform/settings", json=current.json()).status_code == 403


def test_ai_status_and_tasks_when_ai_is_off(admin_client: TestClient) -> None:
    status = admin_client.get("/api/ai/status").json()
    tasks = admin_client.get("/api/ai/tasks").json()
    assert {k: v for k, v in status.items() if k != "active"} == {
        "provider": "none",
        "connected": False,
        "base_url": None,
        "models_available": [],
        "error": "ai_disabled",
    }
    # Modules register their own tasks; each one has an active (default) model.
    assert set(status["active"]) == {t["key"] for t in tasks}
    assert {t["key"]: t["default_model"] for t in tasks} == status["active"]
    assert all(t["key"].startswith(f"{t['module']}.") for t in tasks)


def test_audit_list_filters_and_verify(admin_client: TestClient, client: TestClient) -> None:
    items = admin_client.get("/api/audit").json()["items"]
    assert items[0]["action"] == "auth.login"
    assert set(items[0]) == {
        "id",
        "at",
        "actor",
        "action",
        "module",
        "entity_type",
        "entity_id",
        "summary",
        "request_id",
    }
    assert items[0]["actor"]["username"] == "root"
    assert items[0]["request_id"]
    assert admin_client.get("/api/audit", params={"actor": "ROOT"}).json()["total"] == 1
    assert admin_client.get("/api/audit", params={"actor": "nobody"}).json()["total"] == 0
    assert admin_client.get("/api/audit", params={"module": "risk"}).json()["total"] == 0
    assert admin_client.get("/api/audit", params={"date_from": "2000-01-01"}).json()["total"] == 1
    assert admin_client.get("/api/audit", params={"date_to": "2000-01-01"}).json()["total"] == 0

    verify = admin_client.get("/api/audit/verify").json()
    assert verify == {"valid": True, "checked": 1, "first_broken_id": None}


def test_audit_verify_reports_tampering(admin_client: TestClient, clean_db: Database) -> None:
    first = admin_client.get("/api/audit").json()["items"][0]
    with clean_db.engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(
            text("UPDATE core_audit_events SET entity_id = 'x' WHERE id = :id"), {"id": first["id"]}
        )
    verify = admin_client.get("/api/audit/verify").json()
    assert verify["valid"] is False
    assert verify["first_broken_id"] == first["id"]


def test_audit_requires_permission(client: TestClient, make_user: UserFactory) -> None:
    make_user("pm", "product_manager")
    login(client, "pm")
    response = client.get("/api/audit/verify")
    assert response.status_code == 403
    assert response.json()["error"]["params"] == {"permission": "audit.read"}


def test_jobs_endpoints(
    admin_client: TestClient, client: TestClient, seeded: Session, make_user: UserFactory
) -> None:
    job = enqueue(seeded, "discovery.scan", {"source_id": "s1"})
    enqueue(seeded, "risk.reassess", {})
    seeded.commit()
    detail = admin_client.get(f"/api/jobs/{job.id}").json()
    assert detail.pop("created_at")
    assert detail.pop("updated_at")
    assert detail == {
        "id": str(job.id),
        "kind": "discovery.scan",
        "status": "queued",
        "attempts": 0,
        "progress": None,
        "result": None,
        "error": None,
    }
    assert admin_client.get(f"/api/jobs/{uuid.uuid4()}").status_code == 404
    page = admin_client.get("/api/jobs", params={"kind": "discovery.scan"}).json()
    assert page["total"] == 1
    assert admin_client.get("/api/jobs", params={"status": "failed"}).json()["total"] == 0
    assert admin_client.get("/api/jobs", params={"status": "bogus"}).status_code == 422

    make_user("steward", "data_steward")
    other = TestClient(client.app, headers={"X-Requested-With": "mizan"})
    login(other, "steward")
    assert other.get(f"/api/jobs/{job.id}").status_code == 200  # any role can poll a job
    assert other.get("/api/jobs").status_code == 403  # listing needs jobs.read


def test_ai_status_lists_host_models(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    clean_db: Database,
    session: Session,
    make_user: UserFactory,
) -> None:
    """With Ollama selected, /ai/status reports models from /api/tags (mocked: no model loads)."""
    tags = {
        "models": [
            {
                "name": "iKhalid/ALLaM:7b",
                "size": 4007997234,
                "details": {
                    "family": "llama",
                    "parameter_size": "7.0B",
                    "quantization_level": "Q4_0",
                },
            }
        ]
    }

    def fake_provider(provider: str, base_url: str) -> OllamaProvider:
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=tags))
        return OllamaProvider(base_url, transport=transport)

    monkeypatch.setattr(ai_router, "build_provider", fake_provider)
    client = TestClient(fake_app(settings, clean_db, session), headers=CSRF)
    make_user("root", "admin")
    login(client, "root")
    current = client.get("/api/platform/settings").json()
    current["ai"].update(provider="ollama", models={"alpha.classify": "qwen3:8b"})
    assert client.put("/api/platform/settings", json=current).status_code == 200

    status = client.get("/api/ai/status").json()
    assert status["provider"] == "ollama"
    assert status["connected"] is True
    assert status["error"] is None
    assert status["base_url"] == settings.ollama_base_url
    assert status["models_available"] == [
        {
            "name": "iKhalid/ALLaM:7b",
            "size_bytes": 4007997234,
            "family": "llama",
            "parameter_size": "7.0B",
            "quantization": "Q4_0",
        }
    ]
    assert status["active"] == {"alpha.classify": "qwen3:8b", "notes.draft": "qwen3:8b"}
    tasks = client.get("/api/ai/tasks").json()
    assert tasks[0] == {
        "key": "alpha.classify",
        "module": "alpha",
        "name": {"en": "Classify", "ar": "تصنيف"},
        "default_model": "fake-model:1b",
    }
    assert [t["key"] for t in tasks] == ["alpha.classify", "notes.draft"]  # + core tasks
