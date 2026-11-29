"""Phase-8 tables: baseline (main before Phase 8) against every Phase-8 configuration.

    cd backend
    uv run python ../ml/eval/run_discovery.py phase8-report

Reads eval_results/phase8/baseline/*.json (main's rules and rules + mizan-qwen3-ft:4b-q4km)
and eval_results/phase8/final/*.json (the Phase-8 rules and models, scored once on the test
sets), and prints, per test set and pooled (the three Phase-4/5 sets = 411 columns, and all
four sets), PDPL accuracy with its 95% interval, the safety metrics, and the paired change
against the baseline default (rules + mizan-qwen3-ft:4b-q4km of main) and against main's
rules alone, with the same bootstrap resamples for both sides.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from discovery_eval import metrics as m
from discovery_eval.datasets import LEGACY_TEST_SETS, TEST_SETS

KEYS = (
    "pdpl_accuracy",
    "sensitive_recall",
    "personal_or_sensitive_recall",
    "over_flag_rate",
    "under_flag_rate",
    "type_accuracy",
    "review_share",
)


def _load(directory: Path) -> dict[str, dict[str, Any]]:
    out = {}
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out[f"{directory.name}:{data['approach']}"] = data
    return out


def _rows(data: dict[str, Any], names: tuple[str, ...]) -> list[m.Row] | None:
    rows: list[m.Row] = []
    for name in names:
        block = data["datasets"].get(name)
        if block is None:
            return None
        # Keys are unique within a set; prefix with the set so pooled keys stay unique.
        rows += [m.Row.from_dict({**r, "key": f"{name}:{r['key']}"}) for r in block["rows"]]
    return rows


def _fmt(value: float | None, ci: list[float] | None = None) -> str:
    if value is None:
        return "n/a"
    text = f"{100 * value:.1f}%"
    return text + (f" [{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]" if ci else "")


def _delta(d: dict[str, Any] | None) -> str:
    if d is None:
        return "n/a"
    ci = d["ci"]
    text = f"{100 * d['delta']:+.1f}" + (f" [{100 * ci[0]:+.1f}, {100 * ci[1]:+.1f}]" if ci else "")
    return f"**{text}** *" if d["significant"] else text


def tables(results: Path) -> dict[str, Any]:
    approaches = {**_load(results / "baseline"), **_load(results / "final")}
    groups: dict[str, tuple[str, ...]] = {name: (name,) for name in TEST_SETS}
    groups["pooled 411 (gold, shifa, masar)"] = LEGACY_TEST_SETS
    groups["pooled all four"] = TEST_SETS
    reference = {
        "baseline default": "baseline:rules+llm:mizan-qwen3-ft:4b-q4km",
        "baseline rules": "baseline:rules",
    }
    out: dict[str, Any] = {}
    for group, names in groups.items():
        out[group] = {}
        refs = {k: _rows(approaches[v], names) for k, v in reference.items() if v in approaches}
        for label, data in approaches.items():
            rows = _rows(data, names)
            if rows is None:
                continue
            samples = m.resamples(len(rows))
            entry: dict[str, Any] = {
                "columns": len(rows),
                "point": m.point(rows),
                "ci": m.bootstrap_ci(rows, samples),
                "miss_counts": m.miss_counts(rows),
            }
            for ref_name, ref_rows in refs.items():
                if ref_rows is not None:
                    entry[f"vs {ref_name}"] = m.paired_delta(rows, ref_rows, samples)
            ai = [data["datasets"][n].get("ai") or {} for n in names]
            entry["ai"] = {
                "calls": sum(int(a.get("calls") or 0) for a in ai),
                "second_calls": sum(int(a.get("second_calls") or 0) for a in ai),
                "lowered": sum(int(a.get("columns_lowered") or 0) for a in ai),
                "raised": sum(int(a.get("columns_raised") or 0) for a in ai),
                "model_seconds": round(
                    sum(float(a.get("model_seconds") or 0) for a in ai)
                    + sum(float(a.get("second_model_seconds") or 0) for a in ai),
                    1,
                ),
            }
            out[group][label] = entry
    return out


def report(results: Path) -> str:
    data = tables(results)
    lines: list[str] = []
    for group, entries in data.items():
        lines.append(f"\n**{group}**\n")
        lines.append(
            "| Approach | PDPL accuracy | vs baseline default | vs baseline rules | "
            "Sensitive recall | Personal recall | Over-flag | Under-flag | Review | "
            "Lowered / raised | AI calls (2nd) |"
        )
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for label, e in entries.items():
            p, ci = e["point"], e["ci"]
            ai = e["ai"]
            lines.append(
                f"| {label} | {_fmt(p['pdpl_accuracy'], ci['pdpl_accuracy'])} | "
                f"{_delta((e.get('vs baseline default') or {}).get('pdpl_accuracy'))} | "
                f"{_delta((e.get('vs baseline rules') or {}).get('pdpl_accuracy'))} | "
                f"{_fmt(p['sensitive_recall'], ci['sensitive_recall'])} | "
                f"{_fmt(p['personal_or_sensitive_recall'])} | {_fmt(p['over_flag_rate'])} | "
                f"{_fmt(p['under_flag_rate'])} | {_fmt(p['review_share'])} | "
                f"{ai['lowered']} / {ai['raised']} | {ai['calls']} ({ai['second_calls']}) |"
            )
    return "\n".join(lines)


def write_summary(results: Path) -> Path:
    """The numbers behind the docs, without per-column rows."""
    path = results / "phase8_summary.json"
    data = tables(results)
    path.write_bytes((json.dumps(data, indent=1) + "\n").encode("utf-8"))
    return path
