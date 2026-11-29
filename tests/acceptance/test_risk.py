"""Risk acceptance scenarios R1-R3: data becomes more sensitive, missing information, a new safeguard.

The processing activities are built from the hand-written scenarios in data/scenarios/risk (the
same cases the rules engine is tested on) and created by the product manager; the privacy officer
approves. R1 links the activity to columns Discovery found in this run's legacy export, so the
sensitivity raise travels through the real event bus and worker.
"""

from __future__ import annotations

from typing import Any

import pytest
from conftest import DISCOVERY
from support import Api, activity_body, scenario, wait_until

RISK = "/m/risk"


def create(pm: Api, body: dict[str, Any]) -> dict[str, Any]:
    activity: dict[str, Any] = pm.ok("POST", f"{RISK}/activities", expect=201, json=body)
    return activity


def assessment(api: Api, assessment_id: str) -> dict[str, Any]:
    data: dict[str, Any] = api.ok("GET", f"{RISK}/assessments/{assessment_id}")
    return data


# --------------------------------------------------------------------------- R1 more sensitive
@pytest.mark.acceptance(
    id="R1",
    title="Data becomes more sensitive in the catalog: the assessment is re-assessed, its review "
    "re-prioritised and its approval goes stale",
)
def test_r1_catalog_sensitivity_raise_reprioritises(
    users: dict[str, Api], legacy_source: dict[str, Any], run_id: str, ev: Any
) -> None:
    pm, officer = users["product_manager"], users["privacy_officer"]
    table = legacy_source["filename"].removesuffix(".csv")
    picker = pm.ok("GET", f"{RISK}/catalog/elements", params={"q": table})
    assert picker["available"] is True, "Discovery's catalog.query is not connected"
    elements = {e["column"]: e for e in picker["items"]}
    # A personal, non-special column to raise. The rules read `remarks` as personal free text;
    # with a model connected, its scan pass may already have raised it (AI only raises), and
    # then the e-mail column stands in.
    remarks = next(
        elements[name]
        for name in ("remarks", "ref_no")
        if elements[name]["pdpl_category"] == "personal" and not elements[name]["special_flags"]
    )
    phone = elements["c2"]

    facts = scenario("risk", "RK-004")["previous_facts"]
    body = activity_body(
        facts,
        f"Delivery follow-up calls {run_id}",
        "Customer care lead",
        catalog_element_ids=[remarks["id"], phone["id"]],
    )
    body["data_categories"] = []  # the data comes from the catalog only
    activity = create(pm, body)
    assert {e["basis"] for e in activity["element_list"]} == {"observed"}
    assessment_id = activity["assessment"]["id"]
    submitted = pm.ok("POST", f"{RISK}/assessments/{assessment_id}/submit", json={})
    approved = officer.ok(
        "POST",
        f"{RISK}/assessments/{assessment_id}/approve",
        json={"version": submitted["summary"]["version"], "comment": "Acceptance run"},
    )
    before = approved["summary"]
    assert before["status"] == "approved" and before["stale"] is False
    ev.add(
        "Approved",
        f"activity `{activity['id']}`, assessment `{assessment_id}` v{before['version']}: "
        f"residual {before['residual_level']}, priority {before['review_priority']}",
    )

    # Discovery: the specialist reclassifies the remarks column as health data.
    officer.ok(
        "POST",
        f"{DISCOVERY}/columns/{remarks['id']}/correct",
        json={
            "type_key": "health_condition",
            "reason": "Sampled values mention customers' treatments (manual review)",
        },
    )
    ev.add(
        "Catalog change",
        f"`{remarks['column']}` corrected to health_condition (sensitive) in Discovery",
    )

    def stale() -> dict[str, Any] | None:
        data = assessment(officer, assessment_id)
        return data if data["summary"]["stale"] else None

    after = wait_until(stale, timeout=90, what="the assessment to react to the catalog event")
    summary = after["summary"]
    assert summary["needs_re_review"] is True
    assert summary["contract_status"] == "stale"
    assert summary["priority_raised"] is True
    order = ["P4", "P3", "P2", "P1"]
    assert order.index(summary["review_priority"]) > order.index(before["review_priority"])
    reason = after["re_review_reasons"][-1]
    assert reason["key"] == "catalog_sensitivity_raised"
    assert (reason["from_priority"], reason["priority"]) == (
        before["review_priority"],
        summary["review_priority"],
    )
    assert after["input_hash"] != approved["approved_input_hash"]
    comparison = after["comparisons"][0]
    assert comparison["trigger"] == "catalog_reclassified" and comparison["change"] == "raised"
    linked = pm.ok("GET", f"{RISK}/activities/{activity['id']}")["element_list"]
    element = next(e for e in linked if e["catalog_element_id"] == remarks["id"])
    assert (element["pdpl_category"], element["basis"]) == ("sensitive", "observed")
    overview = officer.ok("GET", f"{RISK}/overview")
    queue = [q["assessment_id"] for q in overview["re_review_queue"]]
    assert assessment_id in queue
    ev.add(
        "After the event",
        f"v{summary['version']}: stale, needs re-review, priority {reason['from_priority']} -> "
        f"{reason['priority']}, inherent {before['inherent_level']} -> {summary['inherent_level']}, "
        f"DPIA required: {after['screening']['required']}; in the officer's re-review queue "
        f"(position {queue.index(assessment_id) + 1} of {len(queue)})",
    )
    ev.add("Stored comparison", f'"{comparison["explanation"]["en"]}"')


# --------------------------------------------------------------------------- R2 missing information
@pytest.mark.acceptance(
    id="R2",
    title="Missing information: the final assessment is blocked until it is completed, and "
    "unknowns never lower the risk",
)
def test_r2_missing_information_blocks_final_assessment(
    users: dict[str, Api], run_id: str, ev: Any
) -> None:
    pm, officer = users["product_manager"], users["privacy_officer"]
    sc = scenario("risk", "RK-005")
    activity = create(pm, activity_body(sc["facts"], f"Loyalty analytics {run_id}", "Loyalty team"))
    assessment_id = activity["assessment"]["id"]
    detail = assessment(pm, assessment_id)
    completeness = detail["completeness"]
    missing = {i["path"] for i in completeness["items"] if i["state"] == "missing"}
    assert missing == set(sc["expected_missing_fields"])
    assert completeness["can_finalise"] is False
    assert completeness["blocked_explanation"]["en"].startswith("Final assessment blocked")
    assert completeness["blocked_explanation"]["ar"]
    # Unknowns count as present: a worst-case provisional level, with the assumptions listed.
    assert detail["result"]["inherent_level"] == sc["expected_inherent_level"] == "high"
    assert detail["summary"]["contract_status"] == "incomplete"
    assumed = {a["factor_id"] for a in detail["assumptions"]}
    assert assumed, "assumptions must be listed apart from confirmed facts"
    ev.add(
        "Incomplete",
        f"assessment `{assessment_id}`: missing {sorted(missing)}; provisional level "
        f"{detail['result']['inherent_level']} (assumed factors {sorted(assumed)})",
    )

    refused = pm.post(f"{RISK}/assessments/{assessment_id}/submit", json={})
    assert refused.status_code == 409
    error = refused.json()["error"]
    assert error["code"] == "risk_assessment_incomplete"
    assert set(error["details"]["missing_fields"]) == missing
    not_submitted = officer.post(f"{RISK}/assessments/{assessment_id}/approve", json={"version": 1})
    assert not_submitted.status_code in (409, 422)
    ev.add(
        "Blocked",
        f"submit -> HTTP 409 `{error['code']}`; approve -> HTTP {not_submitted.status_code} "
        f"`{not_submitted.json()['error']['code']}`",
    )

    requested = pm.ok(
        "POST",
        f"{RISK}/activities/{activity['id']}/evidence-requests",
        json={"paths": sorted(missing), "message": "Please complete before review"},
    )
    assert {r["fact_path"] for r in requested["evidence_requests"]} == missing
    answered = pm.ok(
        "PATCH",
        f"{RISK}/activities/{activity['id']}",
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
    assert {r["status"] for r in answered["evidence_requests"]} == {"answered"}
    detail = assessment(pm, assessment_id)
    assert detail["completeness"]["can_finalise"] is True and detail["assumptions"] == []
    submitted = pm.ok("POST", f"{RISK}/assessments/{assessment_id}/submit", json={})
    approved = officer.ok(
        "POST",
        f"{RISK}/assessments/{assessment_id}/approve",
        json={"version": submitted["summary"]["version"]},
    )
    assert approved["summary"]["status"] == "approved"
    ev.add(
        "Completed",
        f"{len(missing)} evidence requests answered; level {detail['result']['inherent_level']}; "
        f"submitted and approved as v{approved['summary']['version']}",
    )


# --------------------------------------------------------------------------- R3 new safeguard
@pytest.mark.acceptance(
    id="R3",
    title="A new safeguard: the risk is re-assessed and the before/after difference is explained",
)
def test_r3_new_safeguards_reassess_and_explain(
    users: dict[str, Api], run_id: str, ev: Any
) -> None:
    pm = users["product_manager"]
    sc = scenario("risk", "RK-006")
    activity = create(
        pm, activity_body(sc["facts"], f"Customer analytics warehouse {run_id}", "Data team")
    )
    assessment_id = activity["assessment"]["id"]
    assert assessment(pm, assessment_id)["result"]["residual_level"] == "high"

    def add(rule_id: str, evidence: str | None, status: str = "implemented") -> dict[str, Any]:
        result: dict[str, Any] = pm.ok(
            "POST",
            f"{RISK}/assessments/{assessment_id}/mitigations",
            expect=201,
            json={
                "rule_id": rule_id,
                "owner": "Security team",
                "due_date": "2026-12-31",
                "status": status,
                "evidence_ref": evidence,
            },
        )
        return result

    detail = add("MIT-ENCRYPTION", "KMS key policy export")
    assert detail["result"]["residual_level"] == sc["expected_previous_residual_level"]
    for rule_id in ("MIT-TRANSFER-SAFEGUARDS", "MIT-PSEUDONYMISATION", "MIT-ACCESS-CONTROL"):
        detail = add(rule_id, f"Evidence file for {rule_id}")
    result = detail["result"]
    assert (result["inherent_level"], result["residual_level"]) == ("high", "low")
    assert [m["rule_id"] for m in detail["mitigations"] if m["applied"]] == sc[
        "expected_applied_mitigations"
    ]
    assert all(m["owner"] and m["due_date"] for m in detail["mitigations"])
    latest = detail["comparisons"][0]
    assert latest["trigger"] == "mitigation_added" and latest["change"] == "lowered"
    assert latest["explanation"]["en"].startswith("Change: Medium -> Low")
    assert latest["explanation"]["ar"]
    assert any("Applied:" in d["en"] for d in latest["details"])
    ev.add("Inherent / residual", f"{result['inherent_level']} / {result['residual_level']}")
    ev.add("Latest comparison", f'"{latest["explanation"]["en"]}"')
    ev.add(
        "Comparisons stored",
        f"{len(detail['comparisons'])} (one per safeguard change), each with owner and due date",
    )

    # A planned safeguard without evidence is listed but changes nothing, and says why.
    detail = add("MIT-BREACH-READINESS", None, status="planned")
    newest = detail["comparisons"][0]
    assert newest["change"] == "unchanged"
    assert any("no evidence" in d["en"] for d in newest["details"])
    planned = next(m for m in detail["mitigations"] if m["rule_id"] == "MIT-BREACH-READINESS")
    assert planned["applied"] is False and planned["ignored_reason"] == "no_evidence"
    ev.add("Unevidenced safeguard", "listed, not applied (`no_evidence`), risk unchanged")
