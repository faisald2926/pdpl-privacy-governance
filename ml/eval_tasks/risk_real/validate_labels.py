"""Check a labels file against the facts schema and the taxonomy (used by every annotator).

    cd backend
    uv run python ../ml/eval_tasks/risk_real/validate_labels.py <labels.jsonl> [--split test]

Each line: {"id", "facts": {...FactsIn fields...}, "data_types": [taxonomy keys], "note"?}.
Prints the problems and exits non-zero when there are any; also reports missing ids.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "backend"))

from pydantic import ValidationError  # noqa: E402

from app.modules.risk.facts import FactsIn  # noqa: E402
from app.modules.risk.taxonomy import taxonomy  # noqa: E402


def problems(label: dict[str, object], type_keys: set[str]) -> list[str]:
    out: list[str] = []
    extra = set(label) - {"id", "facts", "data_types", "note"}
    if extra:
        out.append(f"unexpected keys {sorted(extra)}")
    facts = label.get("facts")
    if not isinstance(facts, dict):
        return [*out, "facts must be an object"]
    try:
        FactsIn.model_validate(facts)
    except ValidationError as exc:
        out += [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
    types = label.get("data_types")
    if not isinstance(types, list):
        return [*out, "data_types must be a list"]
    out += [f"unknown data type {t!r}" for t in types if t not in type_keys or t == "unknown"]
    if len(set(map(str, types))) != len(types):
        out.append("duplicate data types")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("labels")
    parser.add_argument("--split", help="expect exactly the ids of this split")
    args = parser.parse_args()
    keys = set(taxonomy().types)
    seen: set[str] = set()
    bad = 0
    for n, line in enumerate(Path(args.labels).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        label = json.loads(line)
        seen.add(str(label.get("id")))
        for problem in problems(label, keys):
            bad += 1
            print(f"line {n} ({label.get('id')}): {problem}")
    if args.split:
        rows = (HERE / "descriptions.jsonl").read_text(encoding="utf-8").splitlines()
        want = {json.loads(r)["id"] for r in rows if json.loads(r)["split"] == args.split}
        for missing in sorted(want - seen):
            bad += 1
            print(f"missing label for {missing}")
        for extra in sorted(seen - want):
            bad += 1
            print(f"label for an id outside the split: {extra}")
    print(f"{len(seen)} labels, {bad} problems")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
