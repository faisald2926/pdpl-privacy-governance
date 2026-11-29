"""Inter-annotator agreement on `real_descriptions_test` (two independent annotators).

    python -I agreement.py labels/test_annotator_a.jsonl labels/test_annotator_b.jsonl

Defined before the labels were compared:
* scalar fields (14): one item per (description, field), category = the value or "not stated";
  Cohen's kappa per field and pooled over all scalar items (categories prefixed by the field);
* list fields: one binary item per (description, option), options = the field's enum (data
  types: the taxonomy keys; countries and recipient countries: every code either annotator used);
  kappa pooled per field;
* unit F1 between the annotators over the scoring units of the harness (A as reference; F1 is
  symmetric).
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SCALARS = (
    "purpose_category",
    "legal_basis",
    "controller_type",
    "data_subjects_count",
    "large_scale",
    "transfers_outside_ksa",
    "retention_period",
    "automated_decisions",
    "profiling",
    "continuous_monitoring",
    "new_technology",
    "links_datasets_from_different_sources",
    "access_scope",
    "serious_harm_likely",
)
ENUMS = {
    "data_subject_categories": [
        "customers",
        "employees",
        "job_applicants",
        "patients",
        "students",
        "minors",
        "website_visitors",
        "business_contacts",
        "public",
        "other",
    ],
    "collection_sources": [
        "data_subject",
        "legal_guardian",
        "third_party",
        "publicly_available",
        "other_internal_system",
    ],
    "recipients.role": [
        "processor",
        "sub_processor",
        "independent_controller",
        "public_entity",
        "other",
    ],
}


def load(path: str) -> dict[str, dict[str, Any]]:
    rows = Path(path).read_text(encoding="utf-8").splitlines()
    return {json.loads(r)["id"]: json.loads(r) for r in rows if r.strip()}


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    n = len(pairs)
    if not n:
        return None
    observed = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return None if expected == 1 else round((observed - expected) / (1 - expected), 3)


def list_values(label: dict[str, Any], field: str) -> set[str]:
    facts = label["facts"]
    if field == "data_types":
        return set(label["data_types"])
    if field.startswith("recipients."):
        key = field.split(".", 1)[1]
        return {str(r.get(key)) for r in facts.get("recipients") or [] if r.get(key)}
    return set(facts.get(field) or [])


def units(label: dict[str, Any]) -> set[str]:
    """The harness's scoring units (risk_extract_facts.units), duplicated to keep this
    script dependency-free."""
    facts, out = label["facts"], set()
    for path in SCALARS:
        if facts.get(path) is not None:
            out.add(f"{path}={json.dumps(facts[path])}")
    for path in ("data_subject_categories", "collection_sources", "transfer_countries"):
        value = facts.get(path)
        if value is not None:
            if value == []:
                out.add(f"{path}=[]")
            out.update(f"{path}:{v}" for v in value)
    recipients = facts.get("recipients")
    if recipients is not None:
        if recipients == []:
            out.add("recipients=[]")
        for item in recipients:
            out.add(f"recipients.role:{item['role']}")
            if item.get("country"):
                out.add(f"recipients.country:{item['country']}")
    out.update(f"data_type:{t}" for t in label["data_types"])
    return out


def main() -> None:
    a, b = load(sys.argv[1]), load(sys.argv[2])
    ids = sorted(set(a) & set(b))
    taxonomy = json.loads(
        (HERE.parents[2] / "data" / "taxonomy" / "classification-taxonomy.json").read_text(
            encoding="utf-8"
        )
    )
    enums = dict(ENUMS)
    enums["data_types"] = [t["key"] for t in taxonomy["types"] if t["key"] != "unknown"]
    for field in ("transfer_countries", "recipients.country"):
        enums[field] = sorted(
            {v for i in ids for lab in (a[i], b[i]) for v in list_values(lab, field)}
        )
    out: dict[str, Any] = {"descriptions": len(ids), "scalar": {}, "list": {}}
    pooled: list[tuple[str, str]] = []
    for field in SCALARS:
        pairs = [
            (
                f"{field}={json.dumps(a[i]['facts'].get(field))}",
                f"{field}={json.dumps(b[i]['facts'].get(field))}",
            )
            for i in ids
        ]
        pooled += pairs
        agree = sum(x == y for x, y in pairs)
        out["scalar"][field] = {"kappa": kappa(pairs), "agree": agree, "of": len(pairs)}
    out["scalar_pooled_kappa"] = kappa(pooled)
    list_pooled: list[tuple[str, str]] = []
    for field, options in enums.items():
        pairs = []
        for i in ids:
            va, vb = list_values(a[i], field), list_values(b[i], field)
            pairs += [(str(o in va), str(o in vb)) for o in options]
        list_pooled += [(f"{field}:{x}", f"{field}:{y}") for x, y in pairs]
        out["list"][field] = {"kappa": kappa(pairs), "items": len(pairs)}
    tp = fp = fn = 0
    for i in ids:
        ua, ub = units(a[i]), units(b[i])
        tp, fp, fn = tp + len(ua & ub), fp + len(ub - ua), fn + len(ua - ub)
    out["unit_agreement"] = {
        "both": tp,
        "only_a": fn,
        "only_b": fp,
        "f1": round(2 * tp / (2 * tp + fp + fn), 3),
    }
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
