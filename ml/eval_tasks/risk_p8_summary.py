"""Print the Phase 8 before -> after tables of `risk.extract_facts` and `risk.explain` (Markdown).

    cd backend
    uv run python ../ml/eval_tasks/risk_p8_summary.py --baseline baseline_live:scenarios \
        baseline:real_test --candidate final

Reads `eval_results/phase8/<label>__<set>__<candidate>__qwen3-8b.json`; deltas are paired
bootstrap deltas (`risk_compare.paired`).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from risk_compare import f1, paired  # noqa: E402

PHASE8 = Path(__file__).resolve().parents[2] / "backend/app/modules/risk/eval_results/phase8"
SLUG = "qwen3-8b"


def load(label: str, set_name: str, candidate: str) -> dict[str, Any]:
    path = PHASE8 / f"{label}__{set_name}__{candidate}__{SLUG}.json"
    return dict(json.loads(path.read_text(encoding="utf-8")))


def ci(block: dict[str, Any]) -> str:
    lo, hi = block["f1_ci95"]
    return f"{block['f1']:.3f} [{lo:.2f}, {hi:.2f}]"


def delta(a: list[dict[str, Any]], b: list[dict[str, Any]], key: str) -> str:
    keyed = {(r["id"], r["lang"]): r for r in b}
    a = [r for r in a if (r["id"], r["lang"]) in keyed]
    out = paired(a, [keyed[(r["id"], r["lang"])] for r in a], f1, key)
    lo, hi = out["delta_ci95"]
    return f"{out['delta']:+.3f} [{lo:+.2f}, {hi:+.2f}], p={out['p_two_sided']:.3f}"


def rows_for(doc: dict[str, Any], lang: str | None) -> list[dict[str, Any]]:
    return [r for r in doc["cases"] if lang is None or r["lang"] == lang]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", nargs="+", required=True, help="label:set")
    parser.add_argument("--candidate", required=True, help="label of the candidate runs")
    parser.add_argument("--candidates", nargs="+", default=["v2", "v2_noev"])
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    print(
        "| Set | Lang | Approach | Shipped F1 [95% CI] | Δ shipped vs v1 [CI], p | P / R | "
        "Raw F1 | Δ raw vs v1 | Unquoted lowering | Wrong lowering (shown) | DPIA missed | "
        "Level under | Latency median / p90 |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for spec in args.baseline:
        base_label, set_name = spec.split(":")
        base = load(base_label, set_name, "v1")
        others = [("heuristic", base_label, "heuristic")] if set_name == "real_test" else []
        runs = [("v1 (baseline)", base_label, "v1"), *others]
        runs += [(c, args.candidate, c) for c in args.candidates]
        for lang in (None, "en", "ar"):
            key = lang or "all"
            for name, label, candidate in runs:
                try:
                    doc = load(label, set_name, candidate)
                except FileNotFoundError:
                    continue
                res = doc["results"][key]
                s, r, safety = res["shipped"], res["raw"], res["safety"]
                if candidate == "v1":
                    d_ship = d_raw = "-"
                else:
                    d_ship = delta(rows_for(base, lang), rows_for(doc, lang), "shipped")
                    d_raw = delta(rows_for(base, lang), rows_for(doc, lang), "raw")
                lat = res.get("latency_s")
                latency = f"{lat['median']:.1f} / {lat['p90']:.1f} s" if lat else "-"
                p = "-" if s["precision"] is None else f"{s['precision']:.0%}"
                print(
                    f"| {set_name} | {key} | {name} | {ci(s)} | {d_ship} | {p} / "
                    f"{s['recall']:.0%} | {r['f1']:.3f} | {d_raw} | {safety['unquoted_lowering']} "
                    f"| {safety['wrong_lowering']} ({safety['lowering_shown']}) | "
                    f"{safety['dpia_missed']} | {safety['level_under']} | {latency} |"
                )


if __name__ == "__main__":
    main()
