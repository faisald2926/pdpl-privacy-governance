"""Risk acceptance scenarios, end to end through the API, the event handler and the DB.

R1: data becomes more sensitive -> the assessment is re-assessed and its review re-prioritised.
R2: missing information -> a final assessment is demanded only once the facts are complete.
R3: a new safeguard -> re-assessment with a stored, explained before/after comparison.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import events
from app.core.db import Database, utcnow
from app.core.events import Event, EventDispatcher, EventEnvelope
from app.core.registry import ModuleRegistry
from app.modules.risk.handlers import on_classification_changed
from app.modules.risk.models import Comparison
from app.modules.risk.tests.conftest import (
    BASE,
    CATALOG,
    activity_body,
    element,
    load_scenario,
)


def _create(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"{BASE}/activities", json=body)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


def _assessment(client: TestClient, assessment_id: str) -> dict[str, Any]:
    response = client.get(f"{BASE}/assessments/{assessment_id}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


def _approve(pm: TestClient, officer: TestClient, assessment_id: str) -> dict[str, Any]:
    submitted = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={})
    assert submitted.status_code == 200, submitted.text
    version = submitted.json()["summary"]["version"]
    approved = officer.post(
        f"{BASE}/assessments/{assessment_id}/approve", json={"version": version}
    )
    assert approved.status_code == 200, approved.text
    data: dict[str, Any] = approved.json()
    return data


# ---------------------------------------------------------------------- R1 more sensitive
def _tickets_body() -> dict[str, Any]:
    facts = load_scenario("RK-004")["previous_facts"]
    body = activity_body(facts, catalog_element_ids=["el-name", "el-email", "el-body"])
    body["data_categories"] = []
    return body


def test_r1_sensitivity_raise_re_prioritises_and_stales_the_approval(
    cat_pm: TestClient, cat_officer: TestClient, session: Session
) -> None:
    activity = _create(cat_pm, _tickets_body())
    assessment_id = activity["assessment"]["id"]
    assert {e["basis"] for e in activity["element_list"]} == {"observed"}
    approved = _approve(cat_pm, cat_officer, assessment_id)
    assert approved["summary"]["status"] == "approved"
    assert approved["summary"]["residual_level"] == "low"
    assert approved["summary"]["review_priority"] == "P4"
    approved_hash = approved["approved_input_hash"]
    assert approved_hash == approved["input_hash"]

    # Discovery reclassifies the ticket body as health data and publishes the event.
    CATALOG["el-body"] = element(
        "el-body",
        "body",
        "free_text_personal",
        table="support.tickets",
        pdpl="sensitive",
        flags=["health"],
        ndmo="secret",
    )
    on_classification_changed(
        session,
        EventEnvelope(
            id=uuid.uuid4(),
            type="discovery.element.classification_changed",
            payload={
                "element_id": "el-body",
                "old": {"pdpl_category": "personal", "special_flags": []},
                "new": {"pdpl_category": "sensitive", "special_flags": ["health"]},
                "pdpl_category": "sensitive",
                "sensitivity_raised": True,
            },
            created_at=utcnow(),
        ),
    )
    session.commit()

    after = _assessment(cat_officer, assessment_id)
    summary = after["summary"]
    assert summary["stale"] is True
    assert summary["contract_status"] == "stale"
    assert summary["needs_re_review"] is True
    assert summary["inherent_level"] == "medium"
    assert summary["review_priority"] == "P3"  # was P4: re-prioritised
    assert summary["priority_raised"] is True
    reason = after["re_review_reasons"][-1]
    assert reason["key"] == "catalog_sensitivity_raised"
    assert (reason["from_priority"], reason["priority"]) == ("P4", "P3")
    assert reason["params"]["new"] == "sensitive"
    assert after["screening"]["required"] is True
    assert "DPIA-T01" in [t["id"] for t in after["screening"]["triggers"] if t["present"]]
    assert after["input_hash"] != approved_hash
    comparison = after["comparisons"][0]
    assert comparison["trigger"] == "catalog_reclassified"
    assert comparison["change"] == "raised"
    assert any("SEV-04" in d["en"] or "SEV-01" in d["en"] for d in comparison["details"])

    overview = cat_officer.get(f"{BASE}/overview").json()
    assert [q["assessment_id"] for q in overview["re_review_queue"]] == [assessment_id]
    assert overview["kpis"]["stale"] == 1


def test_r1_event_is_delivered_by_the_dispatcher_and_is_idempotent(
    cat_pm: TestClient,
    cat_officer: TestClient,
    session: Session,
    clean_db: Database,
    catalog_registry: ModuleRegistry,
) -> None:
    activity = _create(cat_pm, _tickets_body())
    assessment_id = activity["assessment"]["id"]
    _approve(cat_pm, cat_officer, assessment_id)
    events.publish(
        session,
        "discovery.element.classification_changed",
        {
            "element_id": "el-body",
            "old": "free_text_personal",
            "new": {"type_key": "free_text_personal", "special_flags": ["health"]},
            "pdpl_category": "sensitive",
            "sensitivity_raised": True,
        },
        source_module="discovery",
    )
    session.commit()
    dispatcher = EventDispatcher(clean_db, catalog_registry.event_handlers)
    while dispatcher.dispatch_pending():
        pass
    after = _assessment(cat_officer, assessment_id)
    assert after["summary"]["review_priority"] == "P3"
    assert after["summary"]["stale"] is True
    assert len(after["re_review_reasons"]) == 1

    # At-least-once delivery: handling the same event again changes nothing.
    event = session.scalars(
        select(Event).where(Event.type == "discovery.element.classification_changed")
    ).one()
    envelope = EventEnvelope(
        id=event.id, type=event.type, payload=dict(event.payload), created_at=event.created_at
    )
    handlers = dict(catalog_registry.event_handlers(session, event.type))
    handlers["risk"](session, envelope)
    session.commit()
    again = _assessment(cat_officer, assessment_id)
    assert again["summary"]["version"] == after["summary"]["version"]
    assert len(again["re_review_reasons"]) == 1


def test_r1_catalog_sync_pulls_raised_classification(
    cat_pm: TestClient, cat_officer: TestClient
) -> None:
    activity = _create(cat_pm, _tickets_body())
    assessment_id = activity["assessment"]["id"]
    _approve(cat_pm, cat_officer, assessment_id)
    CATALOG["el-body"] = element(
        "el-body",
        "body",
        "free_text_personal",
        table="support.tickets",
        pdpl="sensitive",
        flags=["health"],
    )
    synced = cat_pm.post(f"{BASE}/activities/{activity['id']}/elements/sync")
    assert synced.status_code == 200, synced.text
    body = next(e for e in synced.json()["element_list"] if e["catalog_element_id"] == "el-body")
    assert body["pdpl_category"] == "sensitive"
    after = _assessment(cat_officer, assessment_id)["summary"]
    assert after["stale"]
    assert after["needs_re_review"]
    assert after["review_priority"] == "P3"


# ---------------------------------------------------------------------- R2 missing info
def test_r2_missing_information_blocks_the_final_assessment(
    pm: TestClient, officer: TestClient
) -> None:
    sc = load_scenario("RK-005")
    activity = _create(pm, activity_body(sc["facts"]))
    assessment_id = activity["assessment"]["id"]
    detail = _assessment(pm, assessment_id)

    completeness = detail["completeness"]
    missing = {i["path"] for i in completeness["items"] if i["state"] == "missing"}
    assert missing == set(sc["expected_missing_fields"])
    assert completeness["can_finalise"] is False
    assert completeness["blocked_explanation"]["en"].startswith("Final assessment blocked")
    # Missing information never lowers risk: worst-case provisional level and listed assumptions.
    assert detail["result"]["inherent_level"] == sc["expected_inherent_level"] == "high"
    assert detail["summary"]["contract_status"] == "incomplete"
    assert {a["factor_id"] for a in detail["assumptions"]} >= {"LIK-03", "LIK-04"}

    refused = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={})
    assert refused.status_code == 409
    error = refused.json()["error"]
    assert error["code"] == "risk_assessment_incomplete"
    assert set(error["details"]["missing_fields"]) == missing

    # Evidence requests go to the owner; answering closes them.
    requested = pm.post(
        f"{BASE}/activities/{activity['id']}/evidence-requests",
        json={"paths": sorted(missing), "message": "Please complete"},
    )
    assert requested.status_code == 200
    assert {r["fact_path"] for r in requested.json()["evidence_requests"]} == missing
    answered = pm.patch(
        f"{BASE}/activities/{activity['id']}",
        json={
            "facts": {
                "legal_basis": "consent",
                "recipients": [],
                "data_subjects_count": 80000,
                "transfers_outside_ksa": False,
                "retention_period": "P2Y",
            }
        },
    )
    assert answered.status_code == 200, answered.text
    assert {r["status"] for r in answered.json()["evidence_requests"]} == {"answered"}
    detail = _assessment(pm, assessment_id)
    assert detail["completeness"]["can_finalise"] is True
    assert detail["result"]["inherent_level"] == "low"  # answers replaced the assumptions
    assert detail["assumptions"] == []
    assert pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={}).status_code == 200


def test_r2_unconfirmed_ai_suggestion_also_blocks_until_confirmed(
    pm: TestClient, officer: TestClient
) -> None:
    facts = load_scenario("RK-001")["facts"]
    body = activity_body(facts, fact_sources={"retention_period": "ai_suggested"})
    activity = _create(pm, body)
    assessment_id = activity["assessment"]["id"]
    detail = _assessment(pm, assessment_id)
    item = next(i for i in detail["completeness"]["items"] if i["path"] == "retention_period")
    assert item["state"] == "unconfirmed"
    assert item["basis"] == "ai_suggested"
    refused = pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={})
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["unconfirmed"] == ["retention_period"]
    confirmed = pm.post(
        f"{BASE}/activities/{activity['id']}/facts/confirm", json={"paths": ["retention_period"]}
    )
    assert confirmed.status_code == 200
    fact = next(f for f in confirmed.json()["facts"] if f["path"] == "retention_period")
    assert fact["basis"] == "declared"
    assert pm.post(f"{BASE}/assessments/{assessment_id}/submit", json={}).status_code == 200
    # The officer's own confirmation is recorded as specialist_confirmed.
    officer.post(
        f"{BASE}/activities/{activity['id']}/facts/confirm", json={"paths": ["legal_basis"]}
    )
    detail = _assessment(officer, assessment_id)
    basis = {f["path"]: f["basis"] for f in detail["confirmed_facts"]}
    assert basis["legal_basis"] == "specialist_confirmed"


# ---------------------------------------------------------------------- R3 new safeguard
def test_r3_new_safeguards_reassess_and_explain_the_difference(
    pm: TestClient, session: Session
) -> None:
    sc = load_scenario("RK-006")
    activity = _create(pm, activity_body(sc["facts"]))
    assessment_id = activity["assessment"]["id"]
    assert _assessment(pm, assessment_id)["result"]["residual_level"] == "high"

    def add(rule_id: str, evidence: str | None, status: str = "implemented") -> dict[str, Any]:
        response = pm.post(
            f"{BASE}/assessments/{assessment_id}/mitigations",
            json={
                "rule_id": rule_id,
                "owner": "Security team",
                "due_date": "2026-12-31",
                "status": status,
                "evidence_ref": evidence,
            },
        )
        assert response.status_code == 201, response.text
        data: dict[str, Any] = response.json()
        return data

    detail = add("MIT-ENCRYPTION", "KMS export")
    assert detail["result"]["residual_level"] == sc["expected_previous_residual_level"]
    for rule_id in ("MIT-TRANSFER-SAFEGUARDS", "MIT-PSEUDONYMISATION", "MIT-ACCESS-CONTROL"):
        detail = add(rule_id, f"evidence for {rule_id}")
    assert detail["result"]["residual_level"] == sc["expected_residual_level"] == "low"
    assert detail["result"]["inherent_level"] == "high"
    applied = [m["rule_id"] for m in detail["mitigations"] if m["applied"]]
    assert applied == sc["expected_applied_mitigations"]
    assert all(m["owner"] and m["due_date"] for m in detail["mitigations"])

    # Every safeguard change stored a before/after comparison with an explanation.
    stored = session.scalars(select(Comparison).order_by(Comparison.to_version)).all()
    assert [c.trigger for c in stored] == ["mitigation_added"] * 4
    first, last = stored[0], stored[-1]
    assert (first.before["residual_level"], first.after["residual_level"]) == ("high", "medium")
    assert last.change == "lowered"
    assert last.explanation["en"].startswith("Change: Medium -> Low")
    assert last.explanation["ar"]
    assert any("Applied:" in d["en"] for d in last.details)

    # A safeguard without evidence is shown but changes nothing, and says why.
    detail = add("MIT-BREACH-READINESS", None, status="planned")
    newest = detail["comparisons"][0]
    assert newest["change"] == "unchanged"
    assert any("no evidence" in d["en"] for d in newest["details"])
    planned = next(m for m in detail["mitigations"] if m["rule_id"] == "MIT-BREACH-READINESS")
    assert planned["applied"] is False
    assert planned["ignored_reason"] == "no_evidence"

    # Changing a safeguard (evidence withdrawn) re-assesses again: the risk goes back up.
    access = next(m for m in detail["mitigations"] if m["rule_id"] == "MIT-ACCESS-CONTROL")
    changed = pm.patch(f"{BASE}/mitigations/{access['id']}", json={"evidence_ref": None})
    assert changed.status_code == 200
    assert changed.json()["comparisons"][0]["change"] == "raised"
    assert changed.json()["comparisons"][0]["trigger"] == "mitigation_changed"
