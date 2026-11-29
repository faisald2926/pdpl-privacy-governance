"""Paired comparison of two Phase 8 runs on the same cases (bootstrap over cases).

    python -I risk_compare.py <baseline.json> <candidate.json> [--key shipped|raw] [--lang en]
    python -I risk_compare.py --explain <baseline.json> <candidate.json>

Extraction: delta of micro F1 (candidate - baseline) with a 95% CI from 2,000 paired case
resamples (seed 0) and a two-sided bootstrap p-value. Explain: delta of the share of points
dropped by the grounding check, same procedure.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any

BOOT = 2000


def f1(rows: list[dict[str, Any]], key: str) -> float:
    tp = sum(r[key]["tp"] for r in rows)
    fp = sum(r[key]["fp"] for r in rows)
    fn = sum(r[key]["fn"] for r in rows)
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def drop_rate(rows: list[dict[str, Any]], _: str) -> float:
    written = sum(r["written"] for r in rows)
    return sum(r["dropped"] for r in rows) / written if written else 0.0


def paired(
    a: list[dict[str, Any]], b: list[dict[str, Any]], metric: Any, key: str
) -> dict[str, Any]:
    rng = random.Random(0)  # noqa: S311 - a seeded bootstrap, not security
    n = len(a)
    deltas = []
    for _ in range(BOOT):
        idx = [rng.randrange(n) for _ in range(n)]
        deltas.append(metric([b[i] for i in idx], key) - metric([a[i] for i in idx], key))
    deltas.sort()
    below = sum(d <= 0 for d in deltas) / BOOT
    above = sum(d >= 0 for d in deltas) / BOOT
    return {
        "baseline": round(metric(a, key), 3),
        "candidate": round(metric(b, key), 3),
        "delta": round(metric(b, key) - metric(a, key), 3),
        "delta_ci95": [
            round(deltas[int(0.025 * BOOT)], 3),
            round(deltas[int(0.975 * BOOT) - 1], 3),
        ],
        "p_two_sided": round(min(1.0, 2 * min(below, above)), 4),
        "cases": n,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--key", default="shipped", choices=("shipped", "raw"))
    parser.add_argument("--lang", choices=("en", "ar"))
    parser.add_argument("--explain", action="store_true")
    parser.add_argument("--model", default="qwen3:8b")
    args = parser.parse_args()
    a_doc = json.loads(args.baseline.read_text(encoding="utf-8"))
    b_doc = json.loads(args.candidate.read_text(encoding="utf-8"))
    if args.explain:
        a_rows = a_doc["results"][args.model]["cases"]
        b_rows = b_doc["results"][args.model]["cases"]
        keyed = {r["id"]: r for r in b_rows}
        a_rows = [r for r in a_rows if r["id"] in keyed]
        print(json.dumps(paired(a_rows, [keyed[r["id"]] for r in a_rows], drop_rate, "")))
        return
    a_rows, b_rows = a_doc["cases"], b_doc["cases"]
    if args.lang:
        a_rows = [r for r in a_rows if r["lang"] == args.lang]
        b_rows = [r for r in b_rows if r["lang"] == args.lang]
    keyed = {(r["id"], r["lang"]): r for r in b_rows}
    a_rows = [r for r in a_rows if (r["id"], r["lang"]) in keyed]
    b_rows = [keyed[(r["id"], r["lang"])] for r in a_rows]
    print(json.dumps(paired(a_rows, b_rows, f1, args.key)))


if __name__ == "__main__":
    main()
