"""Print the evaluation results as Markdown tables (used for docs/evaluation-ai-tasks.md).

cd backend
uv run python ../ml/eval_tasks/summary.py
"""

from __future__ import annotations

import json
from typing import Any

from common import BACKEND

RISK = BACKEND / "app" / "modules" / "risk" / "eval_results" / "extract_facts.json"
MODELS = ("iKhalid/ALLaM:7b", "qwen3:8b")


def pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


def risk_row(name: str, block: dict[str, Any]) -> str:
    f, d, fab = block["fields"], block["downstream"], block["fabricated_unknowns"]
    trig, miss = d["dpia_triggers"], d["missing_fields"]
    return (
        f"| {name} | {pct(f['precision'])} | {pct(f['recall'])} | {fab['count']}/{fab['of']} "
        f"| {pct(d['dpia_required_accuracy'])} | {d['dpia_missed']} | {d['dpia_over_called']} "
        f"| {pct(trig['precision'])} / {pct(trig['recall'])} "
        f"| {pct(miss['precision'])} / {pct(miss['recall'])} "
        f"| {pct(d['inherent_level_exact'])} | {d['inherent_level_under']} |"
    )


def latency(entry: dict[str, Any]) -> str:
    lat = entry.get("latency_s")
    return f"{lat['median']:.1f} s median, {lat['max']:.0f} s max" if lat else "-"


def main() -> None:
    risk = json.loads(RISK.read_text(encoding="utf-8"))["results"]
    print("### risk.extract_facts (30 scenarios)\n")
    print(
        "| Approach | Field P | Field R | Fabricated unknowns | DPIA decision acc. | DPIA "
        "missed | DPIA over-called | Triggers P / R | Missing facts P / R | Inherent level "
        "exact | Level under-estimated |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    print(risk_row("Expected facts (oracle)", risk["oracle_expected_facts"]))
    print(risk_row("No extraction (baseline)", risk["baseline_no_extraction"]))
    for lang in ("en", "ar"):
        print(risk_row(f"Heuristic, {lang}", risk["heuristic"][lang]))
        for model in MODELS:
            if model in risk:
                entry = risk[model][lang]
                print(risk_row(f"{model}, {lang} (shipped)", entry["lowering"]))
                print(risk_row(f"{model}, {lang} (raw output)", entry["none"]))
                print(risk_row(f"{model}, {lang} (quote for all)", entry["all"]))
    for model in MODELS:
        if model in risk:
            for lang in ("en", "ar"):
                print(f"\n{model} {lang}: {latency(risk[model][lang])}")


if __name__ == "__main__":
    main()
