"""The AI endpoints end to end (database, AI switched off in tests) and the rule that a stored,
unconfirmed AI suggestion is ignored by the engine until a person confirms it."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.modules.risk.tests.conftest import BASE, activity_body, load_scenario


def _assessment(client: TestClient, assessment_id: str) -> dict[str, Any]:
    response = client.get(f"{BASE}/assessments/{assessment_id}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


def test_extract_and_explain_fall_back_to_the_heuristic_when_ai_is_off(pm: TestClient) -> None:
    extracted = pm.post(
        f"{BASE}/extract-facts",
        json={"text": "SMS marketing to 20,000 customers; contact ops@rawabi.example"},
    )
    assert extracted.status_code == 200, extracted.text
    body = extracted.json()
    assert body["engine"] == "heuristic"
    assert body["model"] is None
    assert body["basis"] == "ai_suggested"
    assert body["fallback_reason"] is None  # AI is off: the heuristic is the engine, no failure
    activity = pm.post(f"{BASE}/activities", json=activity_body(load_scenario("RK-001")["facts"]))
    assessment_id = activity.json()["assessment"]["id"]
    explained = pm.get(f"{BASE}/assessments/{assessment_id}/explain").json()
    assert explained["engine"] == "heuristic"
    assert explained["model"] is None


def test_stored_ai_suggestion_is_ignored_until_confirmed(pm: TestClient) -> None:
    """A suggested "no transfer abroad" does not lower the provisional result; once a person
    confirms it, the engine uses it (re-assessed as a new version)."""
    facts = load_scenario("RK-001")["facts"]
    created = pm.post(
        f"{BASE}/activities",
        json=activity_body(facts, fact_sources={"transfers_outside_ksa": "ai_suggested"}),
    )
    assert created.status_code == 201, created.text
    activity = created.json()
    assessment_id = activity["assessment"]["id"]
    before = _assessment(pm, assessment_id)
    declared = pm.post(f"{BASE}/activities", json=activity_body(facts, name={"en": "B", "ar": "ب"}))
    reference = _assessment(pm, declared.json()["assessment"]["id"])
    assert before["result"]["likelihood_points"] > reference["result"]["likelihood_points"]
    item = next(i for i in before["completeness"]["items"] if i["path"] == "transfers_outside_ksa")
    assert item["state"] == "unconfirmed"
    assert before["completeness"]["can_finalise"] is False
    confirmed = pm.post(
        f"{BASE}/activities/{activity['id']}/facts/confirm",
        json={"paths": ["transfers_outside_ksa"]},
    )
    assert confirmed.status_code == 200, confirmed.text
    after = _assessment(pm, assessment_id)
    assert after["summary"]["version"] == before["summary"]["version"] + 1
    item = next(i for i in after["completeness"]["items"] if i["path"] == "transfers_outside_ksa")
    assert item["state"] == "answered"
    assert after["result"]["likelihood_points"] == reference["result"]["likelihood_points"]
