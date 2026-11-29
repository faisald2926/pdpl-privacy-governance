"""Markdown tables for the Phase-5 write-up (docs/evaluation.md, docs/finetuning.md).

    uv run python ../ml/eval/run_discovery.py phase5-report --base iKhalid/ALLaM:7b \
        --base allam-base:7b-q4km \
        --ft mizan-allam-ft:7b-q4km

Reads the committed results (eval_results/*.json and eval_results/diagnostics/*.json); computes
nothing new except paired differences between two committed approaches.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.modules.discovery.ai.calibration import load_artifact, slug
from discovery_eval import metrics as m
from discovery_eval.datasets import TEST_SETS

HEAD = (
    ("pdpl_accuracy", "PDPL accuracy"),
    ("sensitive_recall", "Sensitive recall"),
    ("over_flag_rate", "Over-flag"),
    ("under_flag_rate", "Under-flag"),
    ("type_accuracy", "Type accuracy"),
    ("ndmo_accuracy", "NDMO accuracy"),
    ("review_share", "Sent to review"),
)
DELTA = (
    "pdpl_accuracy",
    "sensitive_recall",
    "over_flag_rate",
    "under_flag_rate",
    "type_accuracy",
    "review_share",
)


def pct(value: float | None, ci: Sequence[float] | None = None) -> str:
    if value is None:
        return "n/a"
    text = f"{100 * value:.1f}%"
    return text + (f" [{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]" if ci else "")


def delta(d: dict[str, Any] | None) -> str:
    if not d:
        return "n/a"
    if d["delta"] == 0 and (not d["ci"] or d["ci"] == [0.0, 0.0]):
        return "0.0"
    ci = d["ci"]
    text = f"{100 * d['delta']:+.1f}" + (f" [{100 * ci[0]:+.1f}, {100 * ci[1]:+.1f}]" if ci else "")
    return f"**{text} \\***" if d["significant"] else text


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _rows(block: dict[str, Any]) -> list[m.Row]:
    return [m.Row.from_dict(r) for r in block["rows"]]


def report(results: Path, bases: Sequence[str], ft: str) -> str:  # noqa: PLR0912, PLR0915
    files = {"rules only": _load(results / "rules.json")}
    for model in [*bases, ft]:
        files[f"+ {model}"] = _load(results / f"rules_llm_{slug(model)}.json")
    out: list[str] = []
    for name in TEST_SETS:
        out.append(f"\n**{name}**\n")
        out.append("| Approach | " + " | ".join(h for _, h in HEAD) + " | High band (precision) |")
        out.append("|---|" + "---|" * (len(HEAD) + 1))
        for label, data in files.items():
            block = (data.get("datasets") or {}).get(name)
            if not block:
                continue
            cells = [pct(block["metrics"].get(k), block["ci"].get(k)) for k, _ in HEAD]
            high = block["counts"].get("high_band_share", [0, 0])[0]
            prec = block["metrics"].get("high_band_precision")
            out.append(f"| {label} | " + " | ".join(cells) + f" | {high} ({pct(prec)}) |")
    out.append("\n**Paired changes (percentage points, 95% interval; * = excludes zero)**\n")
    out.append(
        "| Set | Comparison | " + " | ".join(k.replace("_", " ") for k in DELTA) + " | raised |"
    )
    out.append("|---|---|" + "---|" * (len(DELTA) + 1))
    rules, f = files["rules only"], files[f"+ {ft}"]
    for name in TEST_SETS:
        rb = (rules.get("datasets") or {}).get(name)
        for label, data in [(b, files[f"+ {b}"]) for b in bases] + [(ft, f)]:
            block = (data.get("datasets") or {}).get(name)
            if not block or not rb:
                continue
            ours, theirs = _rows(block), _rows(rb)
            d = m.paired_delta(ours, theirs, m.resamples(len(ours)))
            raised = (block.get("ai") or {}).get("columns_raised", 0)
            out.append(
                f"| {name} | {label} vs rules | "
                + " | ".join(delta(d.get(k)) for k in DELTA)
                + f" | {raised} |"
            )
        fb = (f.get("datasets") or {}).get(name)
        for base in bases:
            bb = (files[f"+ {base}"].get("datasets") or {}).get(name)
            if bb and fb:
                d = m.paired_delta(_rows(fb), _rows(bb), m.resamples(len(fb["rows"])))
                out.append(
                    f"| {name} | {ft} vs {base} | "
                    + " | ".join(delta(d.get(k)) for k in DELTA)
                    + " | |"
                )
    out.append("\n**AI cost (as generated)**\n")
    out.append("| Set | Model | Columns sent | Requests | Invalid | Mean / p95 latency | ECE |")
    out.append("|---|---|---|---|---|---|---|")
    for name in TEST_SETS:
        for label, data in list(files.items())[1:]:
            block = (data.get("datasets") or {}).get(name)
            if not block:
                continue
            ai = block.get("ai") or {}
            out.append(
                f"| {name} | {label[2:]} | {ai.get('columns_sent')} | {ai.get('calls')} | "
                f"{ai.get('invalid_calls')} | {ai.get('latency_mean_s')} / "
                f"{ai.get('latency_p95_s')} s | {block.get('ece')} |"
            )
    alone = _load(results / "diagnostics" / "model_alone.json")
    if alone:
        out.append("\n**Model alone (no rules; every scored column sent)**\n")
        keys = ("pdpl_accuracy", "type_accuracy", "ndmo_accuracy", "sensitive_recall",
                "over_flag_rate", "under_flag_rate")  # fmt: skip
        out.append(
            "| Set | Model | " + " | ".join(k.replace("_", " ") for k in keys) + " | answered |"
        )
        out.append("|---|---|" + "---|" * (len(keys) + 1))
        for name in TEST_SETS:
            for model, blocks in alone["models"].items():
                block = blocks.get(name)
                if not block:
                    continue
                cells = [pct(block["metrics"].get(k), block["ci"].get(k)) for k in keys]
                share = block["ai"]["answered_share"]
                out.append(f"| {name} | {model} | " + " | ".join(cells) + f" | {pct(share)} |")
        for title, pair in (alone.get("paired") or {}).items():
            cells = [delta(pair.get(k)) for k in keys]
            out.append(f"| {title} | (paired) | " + " | ".join(cells) + " | |")
    artifact = load_artifact(ft)
    if artifact is not None:
        out.append("\n**Calibration of the fine-tuned model (dev only)**\n")
        out.append(f"- fitted on {artifact.fitted_on}, {artifact.n_samples} columns")
        out.append(f"- chosen: {artifact.selection.get('chosen')}")
        band = artifact.agreement_band
        shown = band.model_dump() if band else artifact.selection.get("agreement_band")
        out.append(f"- agreement band: {shown}")
    for diag in ("latency.json", "scan_time.json"):
        data = _load(results / "diagnostics" / diag)
        for run in data.get("runs", []):
            out.append(f"- {diag[:-5]}: {run}")
    return "\n".join(out)
