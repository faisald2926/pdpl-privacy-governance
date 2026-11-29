"""Risk visuals and the explore extension of `risk.query`.

Data-flow map (stages, factor overlays, unknown nodes counted as present, safeguards attached to
the factors they address), the before/after steps (R3), the action board, the catalog lineage,
the re-review reasons (R1) and every `RiskExploreQuery` method, with and without the catalog.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditEvent
from app.core.contracts import RISK_QUERY, RiskActionQuery, RiskExploreQuery, RiskQuery
from app.core.db import utcnow
from app.core.events import EventEnvelope
from app.core.registry import ModuleRegistry
from app.modules.risk.handlers import on_classification_changed
from app.modules.risk.tests.conftest import BASE, CATALOG, element


def _create(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"{BASE}/activities", json=body)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


def _get(client: TestClient, path: str) -> dict[str, Any]:
    response = client.get(f"{BASE}{path}")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


COMPLETE_FACTS: dict[str, Any] = {
    "purpose_category": "profiling_personalisation",
    "legal_basis": "consent",
    "controller_type": "private_entity",
    "data_subject_categories": ["customers"],
    "data_subjects_count": 400000,
    "large_scale": True,
    "collection_sources": ["data_subject"],
    "recipients": [
        {"name": "Cloud analytics", "role": "processor", "country": "IE"},
        {"name": "Ad partner", "role": "independent_controller", "country": "SA"},
    ],
    "transfers_outside_ksa": True,
    "transfer_countries": ["IE"],
    "retention_period": "indefinite",
    "automated_decisions": "none",
    "profiling": True,
    "continuous_monitoring": False,
    "new_technology": False,
    "links_datasets_from_different_sources": False,
    "access_scope": "team",
    "serious_harm_likely": False,
}


def _complete_body(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": {"en": "App personalisation", "ar": "تخصيص التطبيق"},
        "purpose": {"en": "Recommend products", "ar": "اقتراح المنتجات"},
        "owner": "Majed",
        "systems": ["Mobile app"],
        "internal_recipients": ["Digital"],
        "facts": dict(COMPLETE_FACTS),
        "data_categories": [
            {"label": "Precise location", "type": "geolocation"},
            {"label": "Health notes", "type": "health_condition"},
            {"label": "E-mail", "type": "email"},
        ],
    }
    body.update(extra)
    return body


def _node(flow: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in flow["nodes"] if n["id"] == node_id)


# ---------------------------------------------------------------------- data-flow map
def test_flow_map_draws_every_stage_and_anchors_the_factors(pm: TestClient) -> None:
    activity = _create(pm, _complete_body())
    assessment_id = activity["assessment"]["id"]
    pm.post(
        f"{BASE}/assessments/{assessment_id}/mitigations",
        json={
            "rule_id": "MIT-TRANSFER-SAFEGUARDS",
            "owner": "Legal",
            "status": "implemented",
            "evidence_ref": "SCC annex",
        },
    )
    pm.post(
        f"{BASE}/assessments/{assessment_id}/mitigations",
        json={"rule_id": "MIT-ENCRYPTION", "owner": "Cloud team", "status": "planned"},
    )
    flow = _get(pm, f"/activities/{activity['id']}/flow")

    stages = {n["stage"] for n in flow["nodes"]}
    assert stages == {
        "subjects",
        "sources",
        "data",
        "systems",
        "purpose",
        "recipients",
        "countries",
        "retention",
    }
    assert flow["catalog_available"] is False
    # Cross-border transfer sits on the foreign country and on the edge into it.
    ireland = _node(flow, "country:IE")
    assert ireland["cross_border"] is True
    assert "LIK-03" in ireland["factor_ids"]
    cross = [e for e in flow["edges"] if e["cross_border"]]
    assert cross
    assert all("LIK-03" in e["factor_ids"] and e["target"] == "country:IE" for e in cross)
    assert _node(flow, "country:SA")["cross_border"] is False
    # Sensitive data on its element group; indefinite retention on the retention node.
    health = _node(flow, "data:health")
    assert health["sensitive"] is True
    assert {"SEV-01", "SEV-04"} <= set(health["factor_ids"])
    assert _node(flow, "data:location")["sensitive"] is False
    assert "LIK-04" in _node(flow, "retention")["factor_ids"]
    assert "SEV-A1" in _node(flow, "volume")["factor_ids"]
    # Recipients by kind: internal, processor (LIK-02), third party (LIK-01).
    recipients = {n["id"]: n for n in flow["nodes"] if n["kind"] == "recipient"}
    assert recipients["internal:0"]["role"] == "internal"
    assert recipients["recipient:0"]["role"] == "processor"
    assert "LIK-02" in recipients["recipient:0"]["factor_ids"]
    assert recipients["recipient:1"]["role"] == "third_party"
    assert "LIK-01" in recipients["recipient:1"]["factor_ids"]
    # Safeguards attach to the factors they address: evidenced vs planned.
    by_rule = {m["rule_id"]: m for m in flow["mitigations"]}
    transfer = by_rule["MIT-TRANSFER-SAFEGUARDS"]
    assert transfer["factor_ids"] == ["LIK-03"]
    assert transfer["applied"] is True
    assert "country:IE" in transfer["node_ids"]
    assert transfer["id"] in ireland["mitigation_ids"]
    encryption = by_rule["MIT-ENCRYPTION"]
    assert encryption["applied"] is False
    assert encryption["ignored_reason"] == "no_evidence"
    assert encryption["node_ids"] == ["system:0"]
    factor = next(f for f in flow["factors"] if f["id"] == "LIK-03")
    assert factor["mitigation_ids"] == [transfer["id"]]
    assert flow["missing"] == []
    assert not [n for n in flow["nodes"] if n["state"] == "unknown"]
    # Edges only join known nodes, left to right.
    ids = {n["id"]: n["stage"] for n in flow["nodes"]}
    order = [
        "subjects",
        "sources",
        "data",
        "systems",
        "purpose",
        "recipients",
        "countries",
        "retention",
    ]
    for edge in flow["edges"]:
        assert order.index(ids[edge["source"]]) < order.index(ids[edge["target"]])


def test_flow_map_unknown_facts_are_dashed_nodes_counted_as_present(pm: TestClient) -> None:
    facts = {
        k: v
        for k, v in COMPLETE_FACTS.items()
        if k
        not in (
            "recipients",
            "retention_period",
            "transfers_outside_ksa",
            "transfer_countries",
            "data_subjects_count",
            "large_scale",
        )
    }
    facts["legal_basis"] = "undetermined"
    activity = _create(pm, _complete_body(facts=facts))
    requested = pm.post(
        f"{BASE}/activities/{activity['id']}/evidence-requests", json={"paths": ["recipients"]}
    )
    assert requested.status_code == 200
    flow = _get(pm, f"/activities/{activity['id']}/flow")
    assert flow["assessment_state"] == "blocked_missing_information"

    recipients = _node(flow, "unknown:recipients")
    assert recipients["state"] == "unknown"
    assert recipients["kind"] == "unknown"
    assert {"LIK-01", "LIK-02", "LIK-03"} <= set(recipients["assumed_factor_ids"])
    assert recipients["blocks_final"] is True
    assert recipients["open_request_id"] is not None
    retention = _node(flow, "unknown:retention_period")
    assert retention["assumed_factor_ids"] == ["LIK-04"]
    assert retention["open_request_id"] is None
    assert "LIK-03" in _node(flow, "unknown:transfers_outside_ksa")["assumed_factor_ids"]
    assert "SEV-A1" in _node(flow, "unknown:data_subjects_count")["assumed_factor_ids"]
    legal = _node(flow, "unknown:legal_basis")  # "undetermined" counts as missing
    assert legal["blocks_final"] is True
    assert legal["assumed_factor_ids"] == []
    # Assumed factors point at the unknown nodes, and the edges into them.
    lik04 = next(f for f in flow["factors"] if f["id"] == "LIK-04")
    assert lik04["assumed"] is True
    assert lik04["node_ids"] == ["unknown:retention_period"]
    assert lik04["edge_ids"]
    missing = {m["path"]: m for m in flow["missing"]}
    assert set(missing) == {
        "legal_basis",
        "recipients",
        "data_subjects_count",
        "transfers_outside_ksa",
        "retention_period",
    }
    assert missing["recipients"]["node_id"] == "unknown:recipients"
    assert missing["recipients"]["open_request_id"] is not None


def test_flow_map_ai_suggestion_is_shown_but_not_counted(pm: TestClient) -> None:
    activity = _create(pm, _complete_body(fact_sources={"retention_period": "ai_suggested"}))
    flow = _get(pm, f"/activities/{activity['id']}/flow")
    retention = _node(flow, "retention")
    assert retention["state"] == "suggested"
    assert retention["value"] == "indefinite"
    assert retention["assumed_factor_ids"] == ["LIK-04"]  # unknown to the engine until confirmed
    assert retention["blocks_final"] is True
    assert [m["state"] for m in flow["missing"]] == ["unconfirmed"]


def test_flow_map_links_catalog_elements(cat_pm: TestClient) -> None:
    body = _complete_body(catalog_element_ids=["el-email", "el-geo"])
    body["data_categories"] = []
    activity = _create(cat_pm, body)
    flow = _get(cat_pm, f"/activities/{activity['id']}/flow")
    assert flow["catalog_available"] is True
    contact = _node(flow, "data:contact")
    assert [e["catalog_element_id"] for e in contact["elements"]] == ["el-email"]
    assert _node(flow, "catalog:rawabi_retail")["kind"] == "catalog_source"
    assert any(
        e["source"] == "data:contact" and e["target"] == "catalog:rawabi_retail"
        for e in flow["edges"]
    )
    assert cat_pm.get(f"{BASE}/activities/{uuid.uuid4()}/flow").status_code == 404


# ---------------------------------------------------------------------- before / after (R3)
def test_steps_walk_from_inherent_through_safeguards_to_residual(pm: TestClient) -> None:
    activity = _create(pm, _complete_body())
    assessment_id = activity["assessment"]["id"]
    for rule_id, status, evidence in (
        ("MIT-TRANSFER-SAFEGUARDS", "implemented", "SCC annex"),
        ("MIT-PSEUDONYMISATION", "implemented", "Tokenisation design"),
        ("MIT-HUMAN-REVIEW", "implemented", "Review procedure"),  # not relevant here
        ("MIT-ENCRYPTION", "in_progress", None),
    ):
        response = pm.post(
            f"{BASE}/assessments/{assessment_id}/mitigations",
            json={"rule_id": rule_id, "owner": "Owner", "status": status, "evidence_ref": evidence},
        )
        assert response.status_code == 201, response.text
    pm.post(
        f"{BASE}/assessments/{assessment_id}/mitigations",
        json={"title": {"en": "Staff training", "ar": ""}, "owner": "HR", "status": "planned"},
    )
    detail = _get(pm, f"/assessments/{assessment_id}")
    steps = _get(pm, f"/assessments/{assessment_id}/steps")
    kinds = [s["kind"] for s in steps["steps"]]
    assert kinds == ["inherent", "evidenced", "evidenced", "residual", "planned", "projected"]
    first, *_ = steps["steps"]
    assert first["level"] == detail["result"]["inherent_level"]
    transfer = steps["steps"][1]
    assert transfer["rule_id"] == "MIT-TRANSFER-SAFEGUARDS"
    assert transfer["delta_points"] == -1
    assert transfer["comparison"] is not None  # the stored before/after that applied it
    assert transfer["explanation"]["en"]
    assert transfer["explanation"]["ar"]
    pseudo = steps["steps"][2]
    assert pseudo["delta_severity"] == -1  # severity 4 -> 3 (one level at most, RISK-P-005)
    residual = steps["steps"][3]
    assert residual["level"] == detail["result"]["residual_level"]
    assert residual["likelihood_points"] == detail["result"]["likelihood_points_after"]
    assert steps["consistent"] is True
    planned = steps["steps"][4]
    assert planned["rule_id"] == "MIT-ENCRYPTION"
    assert planned["delta_points"] == -1
    assert steps["projected_level"] == detail["result"]["projected_residual_level"]
    reasons = {n["title"]["en"]: n["reason"] for n in steps["not_counted"]}
    assert reasons["Staff training"] == "custom"
    assert "not_relevant" in reasons.values()


def test_steps_capped_severity_reduction_is_explained(pm: TestClient) -> None:
    facts = dict(COMPLETE_FACTS, automated_decisions="solely_automated")
    activity = _create(pm, _complete_body(facts=facts))
    assessment_id = activity["assessment"]["id"]
    for rule_id in ("MIT-PSEUDONYMISATION", "MIT-HUMAN-REVIEW"):
        pm.post(
            f"{BASE}/assessments/{assessment_id}/mitigations",
            json={"rule_id": rule_id, "owner": "O", "status": "implemented", "evidence_ref": "x"},
        )
    steps = _get(pm, f"/assessments/{assessment_id}/steps")["steps"]
    evidenced = [s for s in steps if s["kind"] == "evidenced"]
    assert [s["delta_severity"] for s in evidenced] == [-1, 0]
    assert evidenced[1]["capped"] is True
    assert "RISK-P-005" in evidenced[1]["explanation"]["en"]


# ---------------------------------------------------------------------- action board
def test_action_board_filters_overdue_and_uncovered_risks(
    pm: TestClient, officer: TestClient, session: Session
) -> None:
    first = _create(pm, _complete_body())
    second = _create(pm, _complete_body(name={"en": "Second", "ar": "الثاني"}, owner="Nora"))
    a1, a2 = first["assessment"]["id"], second["assessment"]["id"]
    late = pm.post(
        f"{BASE}/assessments/{a1}/mitigations",
        json={
            "rule_id": "MIT-TRANSFER-SAFEGUARDS",
            "owner": "Legal",
            "status": "in_progress",
            "due_date": (date.today() - timedelta(days=3)).isoformat(),
        },
    ).json()
    pm.post(
        f"{BASE}/assessments/{a2}/mitigations",
        json={"rule_id": "MIT-ACCESS-CONTROL", "owner": "IT", "status": "implemented"},
    )
    board = _get(officer, "/actions")  # read-only roles see the board too
    assert board["counts"]["in_progress"] == 1
    assert board["counts"]["implemented"] == 1
    assert board["counts"]["overdue"] == 1
    assert board["counts"]["unevidenced"] == 1  # implemented without evidence
    overdue = next(i for i in board["items"] if i["overdue"])
    assert overdue["owner"] == "Legal"
    assert {r["key"] for r in overdue["risks"]} == {"disclosure_transfer"}
    assert board["items"][0]["overdue"] is True  # overdue first
    assert set(board["owners"]) == {"IT", "Legal"}
    assert {a["name"]["en"] for a in board["activities"]} == {"App personalisation", "Second"}
    uncovered = {(u["activity_name"]["en"], u["risk_key"]) for u in board["uncovered"]}
    assert ("Second", "disclosure_transfer") in uncovered
    assert ("App personalisation", "disclosure_transfer") not in uncovered
    assert all(u["residual_level"] != "low" for u in board["uncovered"])

    only_it = _get(officer, "/actions?owner=IT")
    assert [i["owner"] for i in only_it["items"]] == ["IT"]
    by_activity = _get(officer, f"/actions?activity_id={first['id']}")
    assert {i["activity_id"] for i in by_activity["items"]} == {first["id"]}
    assert {u["activity_id"] for u in by_activity["uncovered"]} <= {first["id"]}
    planned = _get(officer, "/actions?status=planned")
    assert planned["items"] == []
    assert planned["uncovered"] == []
    assert officer.get(f"{BASE}/actions?level=extreme").status_code == 422

    # Inline update through the existing endpoint: audited; read-only roles cannot.
    changed = pm.patch(
        f"{BASE}/mitigations/{late['mitigations'][0]['id']}",
        json={"owner": "Legal team", "due_date": date.today().isoformat()},
    )
    assert changed.status_code == 200
    assert (
        officer.patch(
            f"{BASE}/mitigations/{late['mitigations'][0]['id']}", json={"owner": "X"}
        ).status_code
        == 403
    )
    actions = list(
        session.scalars(
            select(AuditEvent.action).where(AuditEvent.action == "risk.mitigation.updated")
        )
    )
    assert actions


# ---------------------------------------------------------------------- lineage and R1 reasons
def test_lineage_and_re_review_reason(
    cat_pm: TestClient, cat_officer: TestClient, session: Session
) -> None:
    body = _complete_body(catalog_element_ids=["el-email", "el-body"])
    body["data_categories"] = []
    first = _create(cat_pm, body)
    other = dict(body, name={"en": "Support", "ar": "الدعم"}, catalog_element_ids=["el-email"])
    _create(cat_pm, other)
    lineage = _get(cat_officer, "/lineage")
    assert lineage["catalog_available"] is True
    assert lineage["shared"] == 1
    top = lineage["elements"][0]
    assert top["catalog_element_id"] == "el-email"
    assert top["linked"] is True
    assert {a["name"]["en"] for a in top["activities"]} == {"App personalisation", "Support"}
    assert [e["catalog_element_id"] for e in _get(cat_officer, "/lineage?q=body")["elements"]] == [
        "el-body"
    ]

    CATALOG["el-body"] = element(
        "el-body",
        "body",
        "free_text_personal",
        table="support.tickets",
        pdpl="sensitive",
        flags=["health"],
    )
    on_classification_changed(
        session,
        EventEnvelope(
            id=uuid.uuid4(),
            type="discovery.element.classification_changed",
            payload={
                "element_id": "el-body",
                "new": {"pdpl_category": "sensitive", "special_flags": ["health"]},
                "pdpl_category": "sensitive",
                "sensitivity_raised": True,
            },
            created_at=utcnow(),
        ),
    )
    session.commit()
    overview = _get(cat_officer, "/overview")
    (item,) = overview["re_review_queue"]
    assert item["activity_id"] == first["id"]
    text = item["reasons"][-1]["text"]
    assert "rawabi_retail.support.tickets.body" in text["en"]
    assert "from personal to sensitive (Health data)" in text["en"]
    assert "حساسة" in text["ar"]
    # Heat-map cells list their activities with what the cell's panel shows.
    cell = next(c for c in overview["heatmap_residual"] if c["count"])
    assert {"owner", "status", "residual_level", "inherent", "residual"} <= set(
        cell["activities"][0]
    )


# ---------------------------------------------------------------------- RiskExploreQuery
def test_explore_query_methods(
    cat_pm: TestClient, session: Session, catalog_registry: ModuleRegistry
) -> None:
    body = _complete_body(catalog_element_ids=["el-email", "el-geo"])
    body["data_categories"] = [{"label": "Health notes", "type": "health_condition"}]
    first = _create(cat_pm, body)
    second = _create(
        cat_pm,
        dict(body, name={"en": "Loyalty", "ar": "الولاء"}, catalog_element_ids=["el-orders"]),
    )
    assessment_id = first["assessment"]["id"]
    cat_pm.post(
        f"{BASE}/assessments/{assessment_id}/mitigations",
        json={
            "rule_id": "MIT-ENCRYPTION",
            "owner": "IT",
            "status": "implemented",
            "evidence_ref": "x",
        },
    )
    provider = catalog_registry.capability(RISK_QUERY, session)
    assert isinstance(provider, RiskQuery)
    assert isinstance(provider, RiskExploreQuery)

    all_refs = provider.activities()
    assert [a.name.en for a in all_refs] == ["App personalisation", "Loyalty"]
    assert [a.key for a in provider.activities(q="loyal")] == [second["key"]]
    assert provider.activities(q="الولاء")[0].id == second["id"]
    ref = provider.activity(first["id"])
    assert ref is not None
    assert ref.assessment_id == assessment_id
    assert ref.facts["retention_period"] == "indefinite"
    assert ref.fact_basis["legal_basis"] == "declared"
    observed = [e for e in ref.elements if e.catalog_element_id]
    assert {e.catalog_element_id for e in observed} == {"el-email", "el-geo"}
    assert {e.basis for e in observed} == {"observed"}
    assert any(e.catalog_element_id is None and e.basis == "declared" for e in ref.elements)
    assert provider.activity(str(uuid.uuid4())) is None
    assert provider.activity("not-a-uuid") is None

    detail = provider.assessment_detail(assessment_id)
    assert detail is not None
    assert detail.activity_id == first["id"]
    assert detail.inherent_level in ("high", "very_high")
    assert detail.explanation is not None
    assert detail.explanation.ar
    assert {r.key for r in detail.risks} >= {"unauthorised_access", "disclosure_transfer"}
    assert all(r.factors for r in detail.risks if r.key == "disclosure_transfer")
    assert [m.rule_id for m in detail.mitigations] == ["MIT-ENCRYPTION"]
    assert detail.mitigations[0].evidenced is True
    assert detail.comparisons
    assert detail.comparisons[0].trigger == "mitigation_added"
    assert detail.comparisons[0].change in ("lowered", "unchanged")
    assert detail.re_review_reasons == []
    assert provider.assessment_detail(str(uuid.uuid4())) is None
    assert provider.assessment_detail("nope") is None

    using = provider.activities_using(["el-email"])
    assert [a.id for a in using] == [first["id"]]
    assert [a.id for a in provider.activities_using(["el-orders", "el-geo"])] == [
        first["id"],
        second["id"],
    ]
    assert provider.activities_using([]) == []
    assert provider.activities_using(["unknown"]) == []

    # Phase 7 additions: the DPIA screening with citations, evidence requests and the action
    # board, the same facts the assessment page and /actions show.
    assert isinstance(provider, RiskActionQuery)
    page = cat_pm.get(f"{BASE}/assessments/{assessment_id}").json()
    assert {(t.id, t.present) for t in detail.dpia_screening} == {
        (t["id"], t["present"]) for t in page["screening"]["triggers"]
    }
    assert all(t.citation for t in detail.dpia_screening)
    cat_pm.post(
        f"{BASE}/activities/{first['id']}/evidence-requests",
        json={"paths": ["data_subjects_count"], "message": "How many?"},
    )
    detail = provider.assessment_detail(assessment_id)
    assert detail is not None
    assert [r.fact_path for r in detail.evidence_requests] == ["data_subjects_count"]
    assert detail.evidence_requests[0].label is not None
    board = provider.action_board()
    api_board = cat_pm.get(f"{BASE}/actions").json()
    assert [i.id for i in board.items] == [i["id"] for i in api_board["items"]]
    assert [u.risk_key for u in board.uncovered] == [u["risk_key"] for u in api_board["uncovered"]]
    assert board.counts == api_board["counts"]
    assert board.items[0].owner == "IT"
    assert board.items[0].evidenced is True


def test_explore_query_without_catalog(
    pm: TestClient, session: Session, registry: ModuleRegistry
) -> None:
    activity = _create(pm, _complete_body())
    provider = registry.capability(RISK_QUERY, session)
    assert isinstance(provider, RiskExploreQuery)
    ref = provider.activity(activity["id"])
    assert ref is not None
    assert {e.basis for e in ref.elements} == {"declared"}
    assert all(e.catalog_element_id is None for e in ref.elements)
    assert provider.activities_using(["el-email"]) == []
    flow = _get(pm, f"/activities/{activity['id']}/flow")
    assert flow["catalog_available"] is False
    assert all(e["catalog_element_id"] is None for n in flow["nodes"] for e in n["elements"])
