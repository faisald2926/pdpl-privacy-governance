"""Reference engine for the Risk module, driven entirely by data/legal/risk-rules.yaml.

Rules: unknown facts count as present (RISK-P-001); missing required facts block the final
assessment (RISK-P-002); only evidenced safeguards lower risk (RISK-P-003); severity takes the
highest floor (RISK-P-004) and safeguards cannot push it below the floor (RISK-P-005).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from categories import PDPL_RANK, resolve_category  # shared taxonomy resolution
from jsonlogic import evaluate, truthy

LEGAL_DIR = Path(__file__).resolve().parent.parent
RULES_PATH = LEGAL_DIR / "risk-rules.yaml"
LEVEL_ORDER = ["low", "medium", "high", "very_high"]
PRIORITY_ORDER = ["P4", "P3", "P2", "P1"]


def load_rules(path: Path = RULES_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _kor(*values: bool | None) -> bool | None:
    if any(v is True for v in values):
        return True
    if any(v is None for v in values):
        return None
    return False


def derive_facts(facts: dict[str, Any], threshold: int) -> dict[str, Any]:
    cats_raw = facts.get("data_categories")
    cats = [resolve_category(c) for c in cats_raw] if cats_raw is not None else None
    d: dict[str, Any] = {}
    d["sensitive_data"] = None if not cats else any(c["pdpl_category"] == "sensitive" for c in cats)
    d["data_flags"] = None if not cats else sorted({f for c in cats for f in c["flags"]})

    recipients = facts.get("recipients")
    if recipients is None:
        d["has_recipients"] = d["has_processors"] = d["has_disclosure_recipients"] = None
    else:
        roles = {r["role"] for r in recipients}
        d["has_recipients"] = bool(recipients)
        d["has_processors"] = bool(roles & {"processor", "sub_processor"})
        d["has_disclosure_recipients"] = bool(roles & {"independent_controller", "public_entity", "other"})

    t = facts.get("transfers_outside_ksa")
    countries = facts.get("transfer_countries") or []
    rec_countries = [r.get("country") for r in (recipients or [])]
    if t is True or any(c != "SA" for c in countries) or any(c not in (None, "SA") for c in rec_countries):
        d["cross_border"] = True
    elif t is None or recipients is None or any(c is None for c in rec_countries):
        d["cross_border"] = None
    else:
        d["cross_border"] = False

    subjects = facts.get("data_subject_categories")
    flags = d["data_flags"]
    if (subjects and "minors" in subjects) or (flags is not None and "children" in flags):
        d["minors_involved"] = True
    elif not subjects or flags is None:
        d["minors_involved"] = None
    else:
        d["minors_involved"] = False

    count = facts.get("data_subjects_count")
    large = facts.get("large_scale")
    if large is True or (count is not None and count >= threshold):
        d["large_volume"] = True
    elif count is None:
        # a declared 'not large' without the count does not settle it (missing info never lowers risk)
        d["large_volume"] = None
    else:
        d["large_volume"] = False

    sources = facts.get("collection_sources")
    d["indirect_collection"] = None if not sources else bool({"legal_guardian", "third_party"} & set(sources))

    retention = facts.get("retention_period")
    d["retention_missing_or_indefinite"] = None if retention is None else retention == "indefinite"

    category = facts.get("purpose_category")
    marketing = None if category is None else category in ("marketing", "advertising_awareness", "profiling_personalisation")
    d["marketing_or_profiling"] = _kor(marketing, facts.get("profiling"))
    return d


def missing_fields(facts: dict[str, Any], required: list[dict[str, Any]]) -> list[str]:
    missing = []
    for item in required:
        value = facts.get(item["path"])
        if value is None or value == "":
            missing.append(item["path"])
        elif item.get("empty_is_missing") and isinstance(value, list) and not value:
            missing.append(item["path"])
        elif item.get("undetermined_is_missing") and value == "undetermined":
            missing.append(item["path"])
    return missing


def _present(condition: Any, ctx: dict[str, Any]) -> tuple[bool, bool]:
    """(counts as present, assumed because unknown)."""
    value = truthy(evaluate(condition, ctx))
    if value is None:
        return True, True
    return bool(value), False


def _likelihood_level(points: int, scale: list[dict[str, int]]) -> int:
    level = 1
    for step in sorted(scale, key=lambda s: s["min_points"]):
        if points >= step["min_points"]:
            level = step["level"]
    return level


def assess(facts: dict[str, Any], mitigations: list[dict[str, Any]] | None = None,
           rules: dict[str, Any] | None = None) -> dict[str, Any]:
    rules = rules or load_rules()
    mitigations = mitigations or []
    threshold = rules["parameters"]["large_volume_threshold"]["value"]
    ctx = dict(facts)
    ctx["derived"] = derive_facts(facts, threshold)
    assumptions: list[str] = []

    missing = missing_fields(facts, rules["required_facts"])

    # severity -----------------------------------------------------------------------------------
    sev_cfg = rules["severity"]
    severity = sev_cfg["base_level"]
    severity_factors: list[str] = []
    for f in sev_cfg["floors"]:
        present, assumed = _present(f["condition"], ctx)
        if present:
            severity = max(severity, f["level"])
            severity_factors.append(f["id"])
            if assumed:
                assumptions.append(f["id"])
    for f in sev_cfg["aggravating"]:
        present, assumed = _present(f["condition"], ctx)
        if present:
            severity += f["add"]
            severity_factors.append(f["id"])
            if assumed:
                assumptions.append(f["id"])
    severity = min(4, severity)

    # likelihood ---------------------------------------------------------------------------------
    lik_cfg = rules["likelihood"]
    points = 0
    likelihood_factors: list[str] = []
    for f in lik_cfg["factors"]:
        present, assumed = _present(f["condition"], ctx)
        if present:
            points += f["points"]
            likelihood_factors.append(f["id"])
            if assumed:
                assumptions.append(f["id"])
    likelihood = _likelihood_level(points, lik_cfg["scale"])

    matrix = rules["matrix"]["rows"]
    inherent = matrix[str(severity)][str(likelihood)]
    ctx["computed"] = {"inherent_level": inherent}

    # DPIA triggers (after inherent so IR Art. 25(1)(d) can use it) -------------------------------
    triggers: list[str] = []
    for trig in rules["dpia_triggers"]:
        present, assumed = _present(trig["condition"], ctx)
        if present:
            triggers.append(trig["id"])
            if assumed:
                assumptions.append(trig["id"])

    # mitigations --------------------------------------------------------------------------------
    by_id = {m["id"]: m for m in rules["mitigations"]}
    applied, ignored = [], []
    lik_reduction = sev_reduction = 0
    for m in mitigations:
        rule = by_id.get(m["id"])
        if rule is None:
            ignored.append({"id": m["id"], "reason": "unknown_mitigation"})
            continue
        if not m.get("evidenced"):
            ignored.append({"id": m["id"], "reason": "no_evidence"})
            continue
        relevant = truthy(evaluate(rule["applies_if"], ctx))
        if relevant is False:
            ignored.append({"id": m["id"], "reason": "not_relevant"})
            continue
        applied.append(m["id"])
        if rule["reduces"] == "likelihood_points":
            lik_reduction += rule["amount"]
        else:
            sev_reduction += rule["amount"]
    limits = rules["severity_mitigation_limits"]
    sev_reduction = min(sev_reduction, limits["max_total_reduction"])
    sensitive = ctx["derived"]["sensitive_data"]
    floor = limits["floor_if_sensitive"] if sensitive in (True, None) else limits["floor_otherwise"]
    severity_after = max(min(severity, floor), severity - sev_reduction)
    points_after = max(0, points - lik_reduction)
    likelihood_after = _likelihood_level(points_after, lik_cfg["scale"])
    residual = matrix[str(severity_after)][str(likelihood_after)]

    status = "blocked_missing_information" if missing else "complete"
    prio_cfg = rules["review_priority"]
    priority = prio_cfg["levels"][inherent]["priority"]
    if missing:
        blocked = prio_cfg["blocked_priority"]["priority"]
        priority = max(priority, blocked, key=PRIORITY_ORDER.index)

    return {
        "status": status,
        "missing_fields": missing,
        "assumptions": sorted(set(assumptions)),
        "dpia_required": bool(triggers),
        "dpia_triggers": triggers,
        "severity": severity,
        "severity_factors": severity_factors,
        "likelihood_points": points,
        "likelihood": likelihood,
        "likelihood_factors": likelihood_factors,
        "inherent_level": inherent,
        "applied_mitigations": applied,
        "ignored_mitigations": ignored,
        "severity_after": severity_after,
        "likelihood_points_after": points_after,
        "likelihood_after": likelihood_after,
        "residual_level": residual,
        "priority": priority,
        "derived": ctx["derived"],
    }


def compare_levels(before: str, after: str) -> str:
    b, a = LEVEL_ORDER.index(before), LEVEL_ORDER.index(after)
    return "raised" if a > b else "lowered" if a < b else "unchanged"


__all__ = ["assess", "derive_facts", "load_rules", "missing_fields", "compare_levels", "PDPL_RANK"]
