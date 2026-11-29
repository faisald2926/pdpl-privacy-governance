"""Phase 8 baseline on a NEW test set: score the code of `main` (before Phase 8) on it.

    git archive --format=zip -o main.zip <main-commit> backend/app && unzip main.zip -d <dir>
    cd backend
    PYTHONHASHSEED=0 uv run python ../ml/eval/baseline_main.py --main <dir>/backend \
        --dataset public_real_test [--offline]

The rules, prompt, calibrators and hybrid pass are imported from `<dir>/backend` (main as it
was before any Phase-8 change); only the data loader and the metrics come from this checkout.
The blocks are added to eval_results/phase8/baseline/{rules,rules_llm_<model>}.json, next
to the baseline of the three Phase-4/5 sets.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "backend" / "app" / "modules" / "discovery" / "eval_results" / "phase8"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--main", required=True, help="backend folder of the main commit")
    parser.add_argument("--dataset", action="append", required=True)
    parser.add_argument("--model", default="mizan-qwen3-ft:4b-q4km")
    parser.add_argument("--ollama", default="http://localhost:11434")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--out", default=str(OUT / "baseline"))
    args = parser.parse_args()
    if os.environ.get("PYTHONHASHSEED") != "0":
        raise SystemExit("run with PYTHONHASHSEED=0 (as the harness does)")
    sys.path[:0] = [str(Path(args.main).resolve()), str(HERE)]
    # Everything below `app` is main's code.
    from app.modules.discovery.ai import calibration as cal
    from app.modules.discovery.ai.hybrid import AiPlan, classify_hybrid
    from discovery_eval import metrics as m
    from discovery_eval.datasets import load
    from discovery_eval.llm import CachingLabeler

    import app as main_app

    assert Path(main_app.__file__).resolve().is_relative_to(Path(args.main).resolve())
    out = Path(args.out)
    for approach, model in (("rules", None), (f"rules+llm:{args.model}", args.model)):
        name = "rules.json" if model is None else f"rules_llm_{cal.slug(model)}.json"
        path = out / name
        data = json.loads(path.read_text(encoding="utf-8"))
        labeler = (
            CachingLabeler(model, base_url=args.ollama, offline=args.offline) if model else None
        )
        for ds_name in args.dataset:
            ds = load(ds_name)
            plan = (
                AiPlan(
                    labeler=labeler,
                    strength=cal.strength_for(model),
                    calibrator=cal.calibrator_for(model),
                    only=ds.scored_keys,
                    policy=cal.policy_for(model),
                    agreement_band=cal.agreement_band_for(model),
                )
                if model and labeler
                else AiPlan()
            )
            started = time.monotonic()
            decisions, report = classify_hybrid(ds.profiles, ds.context, plan)
            rows = []
            for d in decisions:
                gold = ds.labels.get(d.key)
                if gold is None:
                    continue
                ai = next((ev for ev in d.evidence if ev.ai), None)
                rows.append(
                    m.Row(
                        key=d.key,
                        gold_type=gold.type_key,
                        gold_pdpl=gold.pdpl,
                        gold_ndmo=gold.ndmo,
                        style=gold.naming_style,
                        type=d.type_key,
                        pdpl=d.pdpl_category,
                        ndmo=d.ndmo_level,
                        band=d.band,
                        certainty=d.certainty,
                        review=d.needs_review,
                        ai_sent=ai is not None,
                        ai_type=ai.type_key if ai else None,
                        ai_pdpl=str(ai.params.get("pdpl")) if ai else None,
                        ai_rationale=str(ai.params.get("rationale"))[:200] if ai else None,
                        reasons=tuple(dict.fromkeys(r.key for r in d.reasons)),
                    )
                )
            rel = m.reliability(rows)
            lat = labeler.log.latencies if labeler else []
            data["datasets"][ds_name] = {
                "dataset": ds_name,
                "split": ds.split,
                "kind": ds.kind,
                "columns": len(rows),
                "metrics": {k: (round(v, 4) if v is not None else None) for k, v in m.point(rows).items()},
                "counts": m.counts(rows),
                "ci": m.bootstrap_ci(rows),
                "confusion": m.confusion(rows),
                "reliability": rel["bins"],
                "ece": rel["ece"],
                "miss_counts": m.miss_counts(rows),
                "ai": {
                    "calls": report.calls,
                    "columns_sent": report.columns_selected,
                    "columns_raised": report.columns_raised,
                    "latency_mean_s": round(sum(lat) / len(lat), 2) if lat else None,
                    "generated": labeler.log.fresh if labeler else 0,
                },
                "code": f"main backend at {Path(args.main).name}",
                "seconds": round(time.monotonic() - started, 1),
                "rows": [r.as_dict() for r in rows],
            }
            print(approach, ds_name, round(m.point(rows)["pdpl_accuracy"] or 0, 4), flush=True)
        text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
        path.write_bytes(text.encode("utf-8"))
        if labeler is not None:
            labeler.transport.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
