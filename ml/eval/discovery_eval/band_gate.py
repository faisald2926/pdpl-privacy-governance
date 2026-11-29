"""The agreement band's acceptance check on the held-out sets (Phase 5).

    uv run python ../ml/eval/run_discovery.py band-gate --model <name>

The band is chosen on dev by `fit --band` and applied once by the first held-out `run`. The
rule, fixed before any test run: on every held-out set that has a rules-only high band, the
band's high-band precision must be at least the rules-only high band's. A band that fails is
removed from the model's calibrator (the dev choice and the rejection stay recorded there), and
`eval_results/diagnostics/agreement_band.json` keeps the measurement. Re-score the approach
afterwards from its cached answers (`run --offline`).
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.modules.discovery.ai.calibration import load_artifact, save_artifact, slug
from discovery_eval.datasets import TEST_SETS

PROTOCOL = (
    "agreement band chosen on dev only (largest high band whose dev precision is at least the "
    "rules-only high band's), applied once to the held-out sets; acceptance rule: test "
    "precision of the high band must be at least the rules-only high band's precision"
)


def band_stats(block: dict[str, Any]) -> dict[str, Any]:
    rows = block["rows"]
    high = [r for r in rows if r["band"] == "high"]
    correct = sum(r["pdpl"] == r["gold_pdpl"] for r in high)
    return {
        "columns": len(rows),
        "high": len(high),
        "high_share": round(len(high) / len(rows), 4),
        "high_correct": correct,
        "high_precision": round(correct / len(high), 4) if high else None,
        "review_share": round(sum(r["review"] for r in rows) / len(rows), 4),
        "high_wrong": [
            {"key": r["key"], "gold": r["gold_pdpl"], "pred": r["pdpl"], "type": r["type"]}
            for r in high
            if r["pdpl"] != r["gold_pdpl"]
        ],
    }


def gate(results: Path, models: Sequence[str]) -> dict[str, bool]:
    rules = json.loads((results / "rules.json").read_text(encoding="utf-8"))
    path = results / "diagnostics" / "agreement_band.json"
    out: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    out["protocol"] = PROTOCOL
    out.setdefault("models", {})
    verdicts: dict[str, bool] = {}
    for model in models:
        data = json.loads((results / f"rules_llm_{slug(model)}.json").read_text(encoding="utf-8"))
        artifact = load_artifact(model)
        spec = artifact.agreement_band if artifact else None
        if artifact is None or spec is None:
            raise SystemExit(f"{model}: no agreement band in its calibrator to check")
        candidates = spec.selection.get("candidates", [])
        entry: dict[str, Any] = {
            "band": {"match": spec.match, "min_certainty": spec.min_certainty},
            "dev": {k: spec.selection.get(k) for k in ("rules", "sets", "criterion")},
            "dev_chosen": next(
                (
                    c
                    for c in candidates
                    if c["match"] == spec.match and c["min_certainty"] == spec.min_certainty
                ),
                None,
            ),
            "test": {},
        }
        passed = True
        for name in TEST_SETS:
            ours = band_stats(data["datasets"][name])
            base = band_stats(rules["datasets"][name])
            ok = base["high_precision"] is None or (
                ours["high_precision"] is not None
                and ours["high_precision"] >= base["high_precision"]
            )
            passed &= ok
            entry["test"][name] = {"rules_only": base, "with_band": ours, "meets_rule": ok}
        entry["accepted"] = passed
        out["models"][model] = entry
        verdicts[model] = passed
        if not passed:
            artifact.selection["agreement_band"] = {
                "chosen_on_dev": {"match": spec.match, "min_certainty": spec.min_certainty},
                "rejected": "test high-band precision below the rules-only high band's; see "
                "eval_results/diagnostics/agreement_band.json",
            }
            artifact.agreement_band = None
            save_artifact(artifact)
    out["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(out, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return verdicts
