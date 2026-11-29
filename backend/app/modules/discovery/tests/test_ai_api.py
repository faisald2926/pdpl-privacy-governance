# ruff: noqa: PT018 - pytest asserts (backend/tests gets the same exemption in pyproject)
"""The AI layer through the scan job, the database and the HTTP API, with a mocked provider."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.calibration import DefaultCalibrator
from app.core.config import Settings
from app.core.jobs import Job
from app.modules.discovery.ai import domains as ai_domains
from app.modules.discovery.ai.hybrid import AiPlan
from app.modules.discovery.ai.labeler import ProviderLabeler
from app.modules.discovery.ai.runtime import AiRuntime, DiscoveryAiSettings
from app.modules.discovery.models import Domain
from app.modules.discovery.tests.test_ai import NIDS, FakeProvider, columns_in, echo_answer
from app.modules.discovery.tests.test_api import M, _columns, _file_source, _scan, login

RuntimeFactory = Callable[..., AiRuntime]


def _answers() -> Callable[[str, str | None, Mapping[str, Any]], dict[str, Any]]:
    columns = echo_answer(
        {
            "remarks": ("health_condition", "sensitive", ["health"]),
            "customer_id": ("internal_reference", "non_personal", []),
        },
        default=("full_name", "personal", []),
    )

    def answer(prompt: str, system: str | None, schema: Mapping[str, Any]) -> dict[str, Any]:
        if "columns" in schema.get("properties", {}):
            return columns(prompt, system, schema)
        return {
            key: f"AI draft {key}" if key.endswith("_en") else f"مسودة {key}"
            for key in schema["properties"]
        }

    return answer


def fake_runtime(provider: FakeProvider, *, connected: bool = True) -> RuntimeFactory:
    def build(session: Session, settings: Settings, *, probe: bool = True) -> AiRuntime:
        labeler = ProviderLabeler(provider, "fake:1b", timeout_s=5)
        plan = (
            AiPlan(labeler=labeler, calibrator=DefaultCalibrator())
            if connected
            else AiPlan(off_reason="ai_unreachable")
        )
        return AiRuntime(
            provider_name="ollama",
            provider=provider,
            model="fake:1b",
            describe_model="fake:1b",
            timeout_s=5,
            connected=connected,
            reason=None if connected else "ai_unreachable",
            settings=DiscoveryAiSettings(),
            plan=plan,
        )

    return build


def test_scan_runs_the_ai_pass_records_the_model_and_drafts_domains(
    admin_client: TestClient,
    session: Session,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = FakeProvider(_answers())
    monkeypatch.setattr("app.modules.discovery.scan.build_runtime", fake_runtime(provider))
    monkeypatch.setattr("app.modules.discovery.ai.domains.build_runtime", fake_runtime(provider))
    source = _file_source(admin_client)
    scan = _scan(admin_client, session, settings, source["id"])
    ai = scan["stats"]["ai"]
    assert ai["status"] == "ok" and ai["model"] == "fake:1b" and ai["calls"] >= 1
    assert ai["columns_selected"] < scan["stats"]["columns"]  # high-band columns were skipped
    sent = {name for r in provider.requests for name in columns_in(r["schema"])}
    assert "col_04" not in sent  # checksum-validated national IDs: high band, not sent
    assert not any(nid in r["prompt"] for r in provider.requests for nid in NIDS)

    cols = _columns(admin_client, source["id"])
    detail = admin_client.get(f"{M}/columns/{cols['customer_id']['id']}").json()
    llm = [s for s in detail["signals"] if s["producer"] == "llm"]
    if llm:  # sent to the model: its signal names the model, and AI never lowered the rules
        assert llm[0]["model"] == "fake:1b" and llm[0]["basis"] == "ai_suggested"
    assert detail["pdpl_category"] != "non_personal" or not llm

    # The describe job was queued after the scan; run it as the worker would.
    job = session.scalars(select(Job).where(Job.kind == ai_domains.JOB_KIND)).first()
    assert job is not None
    confirmed = session.scalars(
        select(Domain).where(Domain.source_id == uuid.UUID(source["id"]))
    ).first()
    assert confirmed is not None
    confirmed.basis = "specialist_confirmed"
    confirmed.description = {"meaning": {"en": "Mine", "ar": "نصي"}}
    session.commit()
    result = ai_domains.describe_domains(session, settings, uuid.UUID(source["id"]))
    session.commit()
    assert result["status"] == "ok" and result["drafted"] >= 1
    domains = admin_client.get(f"{M}/domains", params={"source_id": source["id"]}).json()
    by_id = {d["id"]: d for d in domains}
    assert by_id[str(confirmed.id)]["description"]["meaning"]["en"] == "Mine"  # never overwritten
    drafted = [d for d in domains if d["basis"] == "ai_suggested"]
    assert drafted and drafted[0]["ai_model"] == "fake:1b"
    assert drafted[0]["description"]["meaning"]["en"] == "AI draft meaning_en"
    # Editable: reset restores the templated text.
    r = admin_client.patch(f"{M}/domains/{drafted[0]['id']}", json={"reset": True})
    assert r.status_code == 200 and r.json()["basis"] == "rule"


def test_unreachable_model_scans_rules_only(
    admin_client: TestClient,
    session: Session,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = FakeProvider(_answers())
    monkeypatch.setattr(
        "app.modules.discovery.scan.build_runtime", fake_runtime(provider, connected=False)
    )
    source = _file_source(admin_client)
    scan = _scan(admin_client, session, settings, source["id"])
    assert scan["stats"]["ai"]["status"] == "off"
    assert scan["stats"]["ai"]["reason"] == "ai_unreachable"
    assert provider.requests == []
    cols = _columns(admin_client, source["id"])
    assert cols["col_04"]["type_key"] == "national_id"  # the rules still decide
    detail = admin_client.get(f"{M}/columns/{cols['remarks']['id']}").json()
    assert "ai_unavailable" in {r["key"] for r in detail["reasons"]}
    assert session.scalars(select(Job).where(Job.kind == ai_domains.JOB_KIND)).first() is None


def test_ai_status_settings_and_draft_without_ai(admin_client: TestClient) -> None:
    status = admin_client.get(f"{M}/ai/status").json()
    assert status["connected"] is False and status["reason"] == "ai_disabled"  # tests: AI off
    assert status["settings"]["invocation"] == "selective"
    assert status["calibrated_for"] == "rules"
    r = admin_client.put(
        f"{M}/ai/settings", json={"invocation": "all", "batch_size": 8, "describe_domains": False}
    )
    assert r.status_code == 200 and r.json()["settings"]["invocation"] == "all"
    assert admin_client.get(f"{M}/ai/status").json()["settings"]["batch_size"] == 8
    assert (
        admin_client.put(
            f"{M}/ai/settings",
            json={"invocation": "all", "batch_size": 40, "describe_domains": False},
        ).status_code
        == 422
    )
    source = _file_source(admin_client)
    r = admin_client.post(f"{M}/domains/draft", json={"source_id": source["id"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "discovery_ai_unavailable"


def test_ai_settings_need_the_manage_permission(
    client: TestClient, make_user: Callable[..., object]
) -> None:
    make_user("aud", "auditor")
    login(client, "aud")
    assert client.get(f"{M}/ai/status").status_code == 200
    r = client.put(
        f"{M}/ai/settings", json={"invocation": "all", "batch_size": 8, "describe_domains": True}
    )
    assert r.status_code == 403


def test_evaluation_results_are_served(admin_client: TestClient) -> None:
    body = admin_client.get(f"{M}/evaluation").json()
    if not body["available"]:
        pytest.skip("no committed evaluation results")
    approaches = {a["approach"] for a in body["approaches"]}
    assert "rules" in approaches
    for approach in body["approaches"]:
        for block in approach["datasets"].values():
            assert "rows" not in block  # per-column rows stay on disk
            assert set(block["confusion"]) == {"non_personal", "personal", "sensitive"}
            assert block["misses"] is not None and block["reliability"]
