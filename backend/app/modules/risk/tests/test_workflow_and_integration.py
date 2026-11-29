"""Workflow, permissions, degraded mode, capability, events, dashboard and the demo seed."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.modules.risk as risk_module
from app.core.ai.types import Basis
from app.core.contracts import RISK_QUERY, DataElementRef, RiskQuery
from app.core.events import Event
from app.core.registry import ModuleRegistry
from app.modules.risk import api as risk_api
from app.modules.risk import seed as risk_seed
from app.modules.risk.models import (
    Activity,
    ActivityElement,
    Assessment,
    AssessmentVersion,
    WorkflowEvent,
)
from app.modules.risk.rules import RulesError
from app.modules.risk.seed import seed_demo
from app.modules.risk.tests.conftest import (
    BASE,
    UserFactory,
    activity_body,
    load_scenario,
    user_client,
)


def _create(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"{BASE}/activities", json=body)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


def _complete_activity(client: TestClient, scenario: str = "RK-001") -> dict[str, Any]:
    return _create(client, activity_body(load_scenario(scenario)["facts"]))


# ---------------------------------------------------------------------- degraded mode
def test_degraded_mode_manual_entry_is_declared(pm: TestClient, no_catalog: ModuleRegistry) -> None:
    modules = {m["key"]: m for m in pm.get("/api/platform/modules").json()}
    assert modules["risk"]["status"] == "degraded"
    assert modules["risk"]["reason"]["key"] == "risk.status.catalog_missing"

    picker = pm.get(f"{BASE}/catalog/elements").json()
    assert picker == {"available": False, "items": []}
    activity = _complete_activity(pm)
    assert activity["catalog_available"] is False
    assert {e["basis"] for e in activity["element_list"]} == {"declared"}
    assert all(e["catalog_element_id"] is None for e in activity["element_list"])
    refused = pm.post(
        f"{BASE}/activities/{activity['id']}/elements", json={"catalog_element_ids": ["el-email"]}
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "risk_catalog_unavailable"
    added = pm.post(
        f"{BASE}/activities/{activity['id']}/elements",
        json={"manual": [{"label": "Health notes", "type": "health_condition"}]},
    )
    assert added.status_code == 200
    health = next(e for e in added.json()["element_list"] if e["label"] == "Health notes")
    assert health["pdpl_category"] == "sensitive"
    assert health["flags"] == ["health"]
    assert health["basis"] == "declared"
    unknown = pm.post(
        f"{BASE}/activities/{activity['id']}/elements",
        json={"manual": [{"type": "not_a_type"}]},
    )
    assert unknown.status_code == 422


def test_catalog_connected_element_picker_carries_classification(cat_pm: TestClient) -> None:
    modules = {m["key"]: m for m in cat_pm.get("/api/platform/modules").json()}
    assert modules["risk"]["status"] == "ready"
    picker = cat_pm.get(f"{BASE}/catalog/elements", params={"q": "geo"}).json()
    assert picker["available"] is True
    assert [e["id"] for e in picker["items"]] == ["el-geo"]  # matches the type key
    picker = cat_pm.get(f"{BASE}/catalog/elements", params={"q": "app.events.lat"}).json()
    assert [e["id"] for e in picker["items"]] == ["el-geo"]  # matches table.column
    assert cat_pm.get(f"{BASE}/catalog/elements", params={"q": "zzz"}).json()["items"] == []
    body = activity_body(load_scenario("RK-001")["facts"], catalog_element_ids=["el-geo"])
    body["data_categories"] = []
    activity = _create(cat_pm, body)
    (geo,) = activity["element_list"]
    assert geo["basis"] == "observed"
    assert geo["flags"] == ["location"]
    assert geo["catalog_basis"] == "specialist_confirmed"
    facts = {f["path"]: f for f in activity["facts"]}
    assert facts["data_categories"]["basis"] == "observed"


# ---------------------------------------------------------------------- workflow
def test_workflow_submit_return_resubmit_approve(pm: TestClient, officer: TestClient) -> None:
    activity = _complete_activity(pm)
    assessment_id = activity["assessment"]["id"]
    assert (
        officer.post(f"{BASE}/assessments/{assessment_id}/approve", json={"version": 1}).status_code
        == 409
    )
    submitted = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={"comment": "ready"})
    assert submitted.json()["summary"]["contract_status"] == "in_review"
    assert pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={}).status_code == 409
    assert (
        officer.post(f"{BASE}/assessments/{assessment_id}/return", json={"comment": ""}).status_code
        == 422
    )
    returned = officer.post(
        f"{BASE}/assessments/{assessment_id}/return", json={"comment": "Add the retention evidence"}
    )
    assert returned.json()["summary"]["status"] == "returned"
    assert returned.json()["returned_comment"] == "Add the retention evidence"
    version = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={}).json()["summary"][
        "version"
    ]
    conflict = officer.post(
        f"{BASE}/assessments/{assessment_id}/approve", json={"version": version + 5}
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "risk_version_conflict"
    approved = officer.post(
        f"{BASE}/assessments/{assessment_id}/approve", json={"version": version, "comment": "ok"}
    ).json()
    assert approved["summary"]["status"] == "approved"
    assert approved["approved_input_hash"] == approved["input_hash"]
    assert approved["approved_by"] == "dpo"
    actions = [h["action"] for h in approved["history"]]
    assert actions[:4] == ["approved", "submitted", "returned", "submitted"]
    assert actions[-1] == "created"


def test_any_input_change_after_approval_marks_it_stale(
    pm: TestClient, officer: TestClient
) -> None:
    activity = _complete_activity(pm)
    assessment_id = activity["assessment"]["id"]
    version = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={}).json()["summary"][
        "version"
    ]
    officer.post(f"{BASE}/assessments/{assessment_id}/approve", json={"version": version})
    # Editing only the owner is not an input of the assessment: still approved.
    pm.patch(f"{BASE}/activities/{activity['id']}", json={"owner": "New owner"})
    detail = pm.get(f"{BASE}/assessments/{assessment_id}").json()
    assert detail["summary"]["stale"] is False
    # Changing a fact is: the approval becomes stale and the activity needs re-review.
    pm.patch(f"{BASE}/activities/{activity['id']}", json={"facts": {"data_subjects_count": 250000}})
    detail = pm.get(f"{BASE}/assessments/{assessment_id}").json()
    assert detail["summary"]["stale"] is True
    assert detail["summary"]["contract_status"] == "stale"
    assert detail["re_review_reasons"][0]["key"] == "inputs_changed"
    assert detail["versions"][0]["trigger"] == "facts_changed"
    assert detail["permissions"]["can_submit"] is True
    version = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={}).json()["summary"][
        "version"
    ]
    again = officer.post(
        f"{BASE}/assessments/{assessment_id}/approve", json={"version": version}
    ).json()
    assert again["summary"]["stale"] is False
    assert again["summary"]["needs_re_review"] is False


def test_permissions(app: FastAPI, make_user: UserFactory, pm: TestClient) -> None:
    auditor = user_client(app, make_user, "aud", "auditor")
    activity = _complete_activity(pm)
    assessment_id = activity["assessment"]["id"]
    assert auditor.get(f"{BASE}/activities/{activity['id']}").status_code == 200
    assert auditor.post(f"{BASE}/activities", json=activity_body({})).status_code == 403
    pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={})
    assert (
        pm.post(f"{BASE}/assessments/{assessment_id}/approve", json={"version": 1}).status_code
        == 403
    )
    detail = auditor.get(f"{BASE}/assessments/{assessment_id}").json()
    assert detail["permissions"] == {
        "can_edit": False,
        "can_submit": False,
        "can_approve": False,
        "can_return": False,
        "can_confirm": False,
    }


def test_versions_and_events_are_recorded(
    pm: TestClient, officer: TestClient, session: Session
) -> None:
    activity = _complete_activity(pm)
    assessment_id = activity["assessment"]["id"]
    pm.patch(f"{BASE}/activities/{activity['id']}", json={"facts": {"profiling": True}})
    pm.patch(f"{BASE}/activities/{activity['id']}", json={"facts": {"profiling": True}})  # no-op
    version = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={}).json()["summary"][
        "version"
    ]
    officer.post(f"{BASE}/assessments/{assessment_id}/approve", json={"version": version})
    versions = session.scalars(
        select(AssessmentVersion.trigger).order_by(AssessmentVersion.version)
    ).all()
    assert versions == ["created", "facts_changed"]
    types = session.scalars(select(Event.type).where(Event.source_module == "risk")).all()
    assert types.count("risk.assessment.approved") == 1
    assert "risk.assessment.changed" in types
    assert (session.scalar(select(func.count()).select_from(WorkflowEvent)) or 0) >= 3


def test_validation_errors(pm: TestClient) -> None:
    bad = activity_body({"retention_period": "forever"})
    assert pm.post(f"{BASE}/activities", json=bad).status_code == 422
    assert pm.post(f"{BASE}/activities", json={"name": {"en": ""}, "owner": "x"}).status_code == 422
    activity = _complete_activity(pm)
    taken = activity_body({}, key=activity["key"])
    assert pm.post(f"{BASE}/activities", json=taken).status_code == 409


# ---------------------------------------------------------------------- capability, dashboard
def test_risk_query_capability(
    pm: TestClient, officer: TestClient, session: Session, registry: ModuleRegistry
) -> None:
    _create(pm, activity_body(load_scenario("RK-011")["facts"]))  # very high
    capability = registry.capability(RISK_QUERY, session)
    assert isinstance(capability, RiskQuery)
    (ref,) = capability.assessments()
    assert ref.inherent_level == "very_high"  # the rules' level keys, end to end
    assert ref.inherent_level_key == "very_high"
    assert ref.dpia_required is True
    assert capability.assessment(ref.id) == ref
    assert capability.assessment("not-a-uuid") is None
    assert capability.assessments(status="approved") == []


def test_dashboard_kpis(pm: TestClient, officer: TestClient) -> None:
    _complete_activity(pm)
    _create(pm, activity_body(load_scenario("RK-011")["facts"]))
    board = officer.get("/api/platform/dashboard").json()
    risk = next(m for m in board["modules"] if m["key"] == "risk")
    kpis = {k["key"]: k["value"] for k in risk["kpis"]}
    assert kpis["activities"] == 2
    assert kpis["high_residual"] == 1
    assert kpis["dpia_required"] >= 1
    assert {"pending_approval", "stale"} <= set(kpis)
    overview = pm.get(f"{BASE}/overview").json()
    assert sum(c["count"] for c in overview["heatmap_inherent"]) == 2
    assert len(overview["heatmap_residual"]) == 16


def test_meta_explain_and_extract(pm: TestClient) -> None:
    meta = pm.get(f"{BASE}/meta").json()
    assert meta["rules_version"]
    assert {m["id"] for m in meta["mitigations"]} >= {"MIT-ENCRYPTION"}
    assert any(t["key"] == "geolocation" for t in meta["data_types"])
    activity = _complete_activity(pm)
    explained = pm.get(f"{BASE}/assessments/{activity['assessment']['id']}/explain").json()
    assert explained["engine"] == "heuristic"
    assert explained["summary"]["ar"]
    extracted = pm.post(
        f"{BASE}/extract-facts", json={"text": "SMS marketing to 20,000 customers for 1 year"}
    ).json()
    assert extracted["engine"] == "heuristic"
    assert {"purpose_category", "data_subjects_count", "retention_period"} <= {
        f["path"] for f in extracted["facts"]
    }


def test_saving_unchanged_answers_keeps_their_basis(pm: TestClient, officer: TestClient) -> None:
    facts = load_scenario("RK-001")["facts"]
    activity = _create(pm, activity_body(facts))
    officer.post(
        f"{BASE}/activities/{activity['id']}/facts/confirm", json={"paths": ["legal_basis"]}
    )
    resaved = pm.patch(
        f"{BASE}/activities/{activity['id']}", json={"facts": activity_body(facts)["facts"]}
    )
    basis = {f["path"]: f["basis"] for f in resaved.json()["facts"]}
    assert basis["legal_basis"] == "specialist_confirmed"
    changed = pm.patch(
        f"{BASE}/activities/{activity['id']}", json={"facts": {"legal_basis": "another_law"}}
    )
    basis = {f["path"]: f["basis"] for f in changed.json()["facts"]}
    assert basis["legal_basis"] == "declared"
    cleared = pm.patch(
        f"{BASE}/activities/{activity['id']}", json={"facts": {"retention_period": None}}
    )
    retention = next(f for f in cleared.json()["facts"] if f["path"] == "retention_period")
    assert retention["basis"] is None
    assert retention["missing"] is True


def test_invalid_rules_fail_fast(pm: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> None:
        raise RulesError(["matrix: row 3 must have one cell per likelihood level"])

    monkeypatch.setattr(risk_api, "active_rules", broken)
    response = pm.get(f"{BASE}/overview")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "risk_rules_invalid"
    monkeypatch.setattr(risk_module, "RULES_PROBLEMS", ["broken"])
    modules = {m["key"]: m for m in pm.get("/api/platform/modules").json()}
    assert modules["risk"]["status"] == "needs_setup"
    assert modules["risk"]["reason"]["key"] == "risk.status.rules_invalid"


# ---------------------------------------------------------------------- demo seed
def test_seed_demo_is_idempotent_and_covers_the_states(seeded: Session) -> None:
    seed_demo(seeded)
    seeded.commit()
    seed_demo(seeded)
    seeded.commit()
    rows = {
        a.key: s
        for a, s in seeded.execute(
            select(Activity, Assessment).join(Assessment, Assessment.activity_id == Activity.id)
        ).all()
    }
    assert len(rows) == 7
    assert rows["rawabi-payroll"].status == "approved"
    assert not rows["rawabi-payroll"].stale
    tickets = rows["rawabi-support-tickets"]
    assert tickets.stale
    assert tickets.needs_re_review
    assert tickets.review_priority == "P3"
    assert rows["rawabi-loyalty-analytics"].missing_count == 5
    personalisation = rows["rawabi-app-personalisation"]
    assert (personalisation.inherent_level, personalisation.residual_level) == ("high", "low")
    assert personalisation.status == "submitted"
    assert rows["rawabi-sms-campaigns"].status == "returned"
    assert all(a.name["ar"] and a.name["en"] for a in seeded.scalars(select(Activity)))


def test_seed_links_the_real_catalog_on_a_later_run(
    seeded: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Discovery's scan was queued: the first run falls back to `demo:` ids.
    monkeypatch.setattr(risk_seed, "_catalog_index", lambda _session: {})
    seed_demo(seeded)
    seeded.commit()
    demo = list(
        seeded.scalars(
            select(ActivityElement).where(ActivityElement.catalog_element_id.like("demo:%"))
        )
    )
    assert demo
    versions = {s.id: s.version for s in seeded.scalars(select(Assessment))}

    # The catalog exists now (unreviewed, as after a first scan): a re-run links it.
    index = {
        f"{e.table_name}.{e.column_name}".lower(): DataElementRef(
            id=f"cat-{i}",
            system="Rawabi Retail",
            table=str(e.table_name),
            column=str(e.column_name),
            type_key=e.type_key,
            pdpl_category="personal",
            ndmo_level="confidential",
            basis=Basis.OBSERVED,
            confirmed=False,
        )
        for i, e in enumerate(demo)
    }
    monkeypatch.setattr(risk_seed, "_catalog_index", lambda _session: index)
    seed_demo(seeded)
    seeded.commit()
    linked = list(
        seeded.scalars(select(ActivityElement).where(ActivityElement.id.in_([e.id for e in demo])))
    )
    assert all(e.catalog_element_id and e.catalog_element_id.startswith("cat-") for e in linked)
    assert {(e.system, e.catalog_basis, e.catalog_confirmed) for e in linked} == {
        ("Rawabi Retail", "observed", False)
    }
    # Labels and assessments are untouched by relinking.
    assert {s.id: s.version for s in seeded.scalars(select(Assessment))} == versions
