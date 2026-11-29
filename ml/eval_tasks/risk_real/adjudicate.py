"""Adjudication of the two test annotations into the gold labels (written rule, see DATA_CARD.md).

    python -I adjudicate.py prepare A.jsonl B.jsonl disputes.json
    python -I adjudicate.py apply A.jsonl B.jsonl decisions.json gold.jsonl

Rule: what both annotators labelled is gold. Every disagreement goes to a third, independent
adjudicator who sees the excerpt, the guide and the competing answers in a seeded random order
(not who gave them) and keeps an item only if the excerpt states it or unambiguously implies it
(the guide's principle). Scalar field: one of the competing values or "not stated". List item
given by one annotator: include or exclude. Recipients that differ: the adjudicator writes the
final list from the two versions.

decisions.json: {"<id>": {"scalar": {"<field>": <value or null>}, "items": {"<field>:<item>":
true|false}, "recipients": [...]}}
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `python -I` leaves it out

from agreement import SCALARS, load  # noqa: E402

LISTS = ("data_subject_categories", "collection_sources", "transfer_countries")
SEED = 7


def _recipient_units(facts: dict[str, Any]) -> set[str] | None:
    recipients = facts.get("recipients")
    if recipients is None:
        return None
    out = {f"role:{r['role']}" for r in recipients}
    out |= {f"country:{r['country']}" for r in recipients if r.get("country")}
    return out or {"[]"}


def _list(label: dict[str, Any], field: str) -> list[str] | None:
    if field == "data_types":
        return list(label["data_types"])
    value = label["facts"].get(field)
    return None if value is None else list(value)


def disputes(a: dict[str, Any], b: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    out: dict[str, Any] = {"scalar": {}, "items": [], "recipients": None}
    for field in SCALARS:
        va, vb = a["facts"].get(field), b["facts"].get(field)
        if va != vb:
            options = [v for v in (va, vb) if v is not None]
            rng.shuffle(options)
            out["scalar"][field] = [*options, None]
    for field in (*LISTS, "data_types"):
        la, lb = _list(a, field), _list(b, field)
        if la == [] and lb == []:
            continue
        sa, sb = set(la or []), set(lb or [])
        items = sorted(sa ^ sb)
        out["items"] += [f"{field}:{item}" for item in items]
        if (la == []) != (lb == []):
            out["items"].append(f"{field}:[] (the excerpt says there are none)")
    ra, rb = _recipient_units(a["facts"]), _recipient_units(b["facts"])
    if ra != rb:
        versions = [a["facts"].get("recipients"), b["facts"].get("recipients")]
        rng.shuffle(versions)
        out["recipients"] = versions
    return out


def prepare(path_a: str, path_b: str, target: str) -> None:
    a, b = load(path_a), load(path_b)
    texts = {
        json.loads(r)["id"]: json.loads(r)
        for r in (Path(__file__).parent / "descriptions.jsonl").read_text("utf-8").splitlines()
    }
    rng = random.Random(SEED)
    out = {}
    for i in sorted(a):
        d = disputes(a[i], b[i], rng)
        if d["scalar"] or d["items"] or d["recipients"] is not None:
            out[i] = {"org": texts[i]["org"], "text": texts[i]["text"], "disputes": d}
    Path(target).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)} descriptions with disagreements")


def apply(path_a: str, path_b: str, path_decisions: str, target: str) -> None:
    a, b = load(path_a), load(path_b)
    decisions = json.loads(Path(path_decisions).read_text(encoding="utf-8"))
    lines = []
    for i in sorted(a):
        dec = decisions.get(i, {})
        facts: dict[str, Any] = {}
        for field in SCALARS:
            va, vb = a[i]["facts"].get(field), b[i]["facts"].get(field)
            value = va if va == vb else dec["scalar"][field]
            if value is not None:
                facts[field] = value
        types: list[str] = []
        for field in (*LISTS, "data_types"):
            la, lb = _list(a[i], field), _list(b[i], field)
            sa, sb = set(la or []), set(lb or [])
            keep = sorted((sa & sb) | {x for x in sa ^ sb if dec["items"][f"{field}:{x}"]})
            empty_key = f"{field}:[] (the excerpt says there are none)"
            empty = (la == [] and lb == []) or bool(dec.get("items", {}).get(empty_key))
            if field == "data_types":
                types = keep
            elif keep:
                facts[field] = keep
            elif empty:
                facts[field] = []
        ra, rb = _recipient_units(a[i]["facts"]), _recipient_units(b[i]["facts"])
        recipients = a[i]["facts"].get("recipients") if ra == rb else dec.get("recipients")
        if recipients is not None:
            facts["recipients"] = recipients
        ordered = {k: facts[k] for k in sorted(facts)}
        lines.append(
            json.dumps({"id": i, "facts": ordered, "data_types": types}, ensure_ascii=False)
        )
    Path(target).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(lines)} gold labels")


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(*sys.argv[2:5])
    else:
        apply(*sys.argv[2:6])
