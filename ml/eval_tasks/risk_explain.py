"""How grounded is `risk.explain` with each model? (30 risk scenarios, the engine's results)

    cd backend
    uv run python ../ml/eval_tasks/risk_explain.py [--offline]

For every scenario the engine computes the result; the model explains it. Counted from the
raw answer: points written, points whose rule ids are not all in the result (invented or
foreign factors), summaries that name a wrong level or a foreign id. Counted after `parse`:
points shown, and how often the template had to answer (no grounded point left).

Phase 8: `--pipeline v2` (allowed ids listed with their texts, per-result contract) and
`--set dev` (engine results of the real dev descriptions' labelled facts and the 20
short dev descriptions: for prompt decisions; the 30 scenarios stay the test set). With
`--label` the result goes to `eval_results/phase8/explain__<label>__<set>__<pipeline>.json`.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from common import BACKEND, MODELS, CachingProvider, load_scenarios, provider, write_json

from app.core.ai.providers import AiError
from app.core.ai.service import AiService
from app.modules.risk.ai import EXPLAIN, run_explain, template_summary
from app.modules.risk.engine import MitigationInput, assess
from app.modules.risk.prompts import explain as prompt
from app.modules.risk.prompts.extract_facts import LOW_RISK
from app.modules.risk.rules import active_rules
from app.modules.risk.taxonomy import taxonomy

OUT = BACKEND / "app" / "modules" / "risk" / "eval_results" / "explain.json"
PHASE8 = BACKEND / "app" / "modules" / "risk" / "eval_results" / "phase8"
REAL = BACKEND.parent / "ml" / "eval_tasks" / "risk_real"


def dev_cases(*, completed: bool = False) -> list[dict[str, Any]]:
    """Scenario-shaped cases from the labelled dev and short dev descriptions (57). With
    `completed`, unknown facts get the least risky answer: fewer factors, closer to the scenarios'
    complete facts (the labelled facts alone leave most factors 'assumed')."""
    tax = taxonomy()
    rows = []
    for name in ("real_descriptions_traindev.jsonl", "short_dev.jsonl"):
        lines = (REAL / name).read_text(encoding="utf-8").splitlines()
        rows += [json.loads(line) for line in lines if line.strip()]
    rows = [r for r in rows if r["split"] == "dev"]  # the train split stays for examples
    out = []
    for row in rows:
        facts: dict[str, Any] = {"activity_id": row["id"], **row["facts"]}
        types = row["data_types"]
        if completed:
            facts = {**LOW_RISK, **facts}
            types = types or ["email"]
        if types:
            facts["data_categories"] = [
                {"type": t, "pdpl_category": tax.types[t].pdpl, "flags": list(tax.types[t].flags)}
                for t in types
            ]
        out.append({"id": row["id"], "facts": facts, "mitigations": []})
    return out


def run_model(
    model: str, scenarios: list[dict[str, Any]], cached: CachingProvider, pipeline: str = "v1"
) -> dict[str, Any]:
    rules, tax = active_rules(), taxonomy()
    service = AiService(cached, models={EXPLAIN.key: model}, timeout_s=600)
    counts: Counter[str] = Counter()
    before = len(cached.seconds)
    examples: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for sc in scenarios:
        mitigations = [
            MitigationInput(id=m["id"], evidenced=m["evidenced"]) for m in sc["mitigations"]
        ]
        result = assess(sc["facts"], mitigations, rules, tax)
        try:
            raw = run_explain(service, result, rules, pipeline=pipeline)
        except AiError as exc:
            counts[f"fallback_{exc.code}"] += 1
            continue
        allowed = prompt.allowed_ids(result)
        counts["answers"] += 1
        counts["points_written"] += len(raw.points)
        dropped = 0
        for point in raw.points:
            ids = set(point.factor_ids) | set(prompt.RULE_ID.findall(f"{point.en} {point.ar}"))
            if not point.factor_ids:
                counts["points_without_ids"] += 1
                dropped += 1
            elif not ids <= allowed:
                counts["points_with_foreign_ids"] += 1
                dropped += 1
        parsed = prompt.parse(raw, result, rules, fallback_summary=template_summary(result, rules))
        counts["points_shown"] += len(parsed.points)
        replaced = parsed.summary == template_summary(result, rules)
        if replaced:
            counts["summary_replaced"] += 1
        if not parsed.points:
            counts["template_fallback"] += 1
        rows.append(
            {
                "id": sc["id"],
                "written": len(raw.points),
                "dropped": dropped,
                "shown": len(parsed.points),
                "summary_replaced": replaced,
                "seconds": cached.seconds[-1] if cached.seconds else None,
            }
        )
        if len(examples) < 3:
            examples.append(
                {
                    "id": sc["id"],
                    "summary": parsed.summary.model_dump(),
                    "points": [p.model_dump() for p in parsed.points[:3]],
                    "cited": parsed.cited,
                }
            )
        print(f"{model} {sc['id']} done", flush=True)
    seconds = cached.seconds[before:]
    out: dict[str, Any] = {"counts": dict(counts), "examples": examples, "cases": rows}
    if seconds:
        out["latency_s"] = {"median": statistics.median(seconds), "max": max(seconds)}
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--models", nargs="*", default=list(MODELS))
    parser.add_argument(
        "--refresh", action="store_true", help="ask the models again and overwrite the cache"
    )
    parser.add_argument("--pipeline", choices=("v1", "v2"), default="v1")
    parser.add_argument("--set", choices=("scenarios", "dev", "dev_completed"), default="scenarios")
    parser.add_argument("--label", help="Phase 8 run label (writes to eval_results/phase8)")
    parser.add_argument("--cache-dir", type=Path, help="another cache (e.g. a live rerun)")
    args = parser.parse_args()
    if args.set == "scenarios":
        scenarios = load_scenarios("risk")
    else:
        scenarios = dev_cases(completed=args.set == "dev_completed")
    cached = provider(args.offline, refresh=args.refresh)
    if args.cache_dir is not None:
        cached.cache_dir = args.cache_dir
    results = {model: run_model(model, scenarios, cached, args.pipeline) for model in args.models}
    target = OUT
    if args.label:
        target = PHASE8 / f"explain__{args.label}__{args.set}__{args.pipeline}.json"
    write_json(
        target,
        {
            "task": EXPLAIN.key,
            "pipeline": args.pipeline,
            "set": args.set,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "scenarios": len(scenarios),
            "cache": {"hits": cached.hits, "misses": cached.misses, "changed": cached.changed},
            "results": results,
        },
    )
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
