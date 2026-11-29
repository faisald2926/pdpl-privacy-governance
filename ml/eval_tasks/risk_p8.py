"""Phase 8 evaluation of `risk.extract_facts`: sets, candidates, CIs, safety metrics.

    cd backend
    uv run python ../ml/eval_tasks/risk_p8.py --sets real_dev short_dev --candidates v1 v2 \
        --label dev1                       # calls Ollama on cache misses
    uv run python ../ml/eval_tasks/risk_p8.py ... --offline   # cache only

Sets:
* `scenarios`: the 30 risk scenarios, English and Arabic description of each (60 cases);
  expected = the scenario's facts (incl. answers no text states), as in Phases 4 and 7.
* `real_test`: `risk_real/real_descriptions_test.jsonl` (50, frozen; the SHA-256 is checked);
  `real_dev`, `real_train`: the train/dev descriptions; `short_dev`: 20 synthetic one-sentence
  descriptions (dev only). Expected = the facts the text states (adjudicated gold on test).
Candidates: `heuristic`, `v1` (one prompt, shipped until Phase 8), `v2` (grouped extraction +
evidence pass + normalisation), `v2_noev` (v2 without the evidence pass, an ablation).

Metrics, defined before any test run (docs/evaluation-ai-tasks.md, Phase 8):
* field units as in Phases 4/7 (`risk_extract_facts.units`), micro P/R/F1, **shipped** (what
  the product shows) and **raw** (every schema-valid answer, no quote rule); 95% CI by case
  bootstrap (2,000 resamples, seed 0); per field;
* safety: `unquoted_lowering` = shipped answers without a verbatim quote that lower the
  provisional risk (removing the answer would add a factor or trigger; must be 0);
  `wrong_lowering` = shipped lowering answers whose units are not all expected (an unsafe
  suggestion even with a quote); downstream (suggestions taken as-is): DPIAs missed and inherent
  levels under-estimated against the expected facts;
* latency per description (sum of its calls, wall time incl. queueing).
Per-case counts are written so `risk_compare.py` can compute paired bootstrap deltas.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from common import BACKEND, CachingProvider, Counts, PerField, load_scenarios, provider, write_json
from risk_extract_facts import engine_input as scenario_engine_input
from risk_extract_facts import expected_types, units

from app.core.ai.providers import AiError
from app.core.ai.service import AiService
from app.modules.risk.ai import EXTRACT_FACTS, HeuristicFactExtractor, extract_v2
from app.modules.risk.ai_types import ExtractFactsOutput
from app.modules.risk.engine import MitigationInput, assess
from app.modules.risk.llm import run_messages
from app.modules.risk.prompts import extract_facts as prompt
from app.modules.risk.prompts import extract_facts_v2 as v2_prompt
from app.modules.risk.prompts.extract_facts import present_factors
from app.modules.risk.rules import LEVEL_ORDER, active_rules
from app.modules.risk.taxonomy import taxonomy

HERE = Path(__file__).resolve().parent
REAL = HERE / "risk_real"
OUT = BACKEND / "app" / "modules" / "risk" / "eval_results" / "phase8"
SETS = ("scenarios", "real_test", "real_dev", "real_train", "short_dev")
CANDIDATES = ("heuristic", "v1", "v2", "v2_noev")
BOOT = 2000


@dataclass
class Case:
    id: str
    set: str
    lang: str
    text: str
    facts: dict[str, Any]
    types: list[str]
    expected: set[str]
    expected_dpia: bool
    expected_level: str
    engine_base: dict[str, Any]
    mitigations: list[MitigationInput] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)


def _gold_engine(case_id: str, facts: dict[str, Any], types: list[str]) -> dict[str, Any]:
    tax = taxonomy()
    merged: dict[str, Any] = {"activity_id": case_id, **facts}
    if types:
        merged["data_categories"] = [
            {"type": t, "pdpl_category": tax.types[t].pdpl, "flags": list(tax.types[t].flags)}
            for t in types
        ]
    return merged


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frozen_checksum(name: str) -> str:
    for line in (REAL / "CHECKSUMS").read_text(encoding="utf-8").splitlines():
        digest, _, file = line.partition("  ")
        if file == name:
            return digest
    raise SystemExit(f"{name} is not in CHECKSUMS")


def load_set(name: str) -> list[Case]:
    rules, tax = active_rules(), taxonomy()
    cases: list[Case] = []
    if name == "scenarios":
        for sc in load_scenarios("risk"):
            for lang in ("en", "ar"):
                text = sc.get(f"description_{lang}")
                if not text:
                    continue
                keys = ("activity_id", "activity_name", "purpose")
                cases.append(
                    Case(
                        id=sc["id"],
                        set=name,
                        lang=lang,
                        text=text,
                        facts=dict(sc["facts"]),
                        types=expected_types(sc["facts"]),
                        expected=units(dict(sc["facts"]), expected_types(sc["facts"])),
                        expected_dpia=sc["expected_dpia_required"],
                        expected_level=sc["expected_inherent_level"],
                        engine_base={k: sc["facts"][k] for k in keys if k in sc["facts"]},
                        mitigations=[
                            MitigationInput(id=m["id"], evidenced=m["evidenced"])
                            for m in sc.get("mitigations", [])
                        ],
                        unknown=[p for p in sc["expected_missing_fields"] if p != "purpose"],
                    )
                )
        return cases
    if name == "real_test":
        path = REAL / "real_descriptions_test.jsonl"
        if sha256(path) != frozen_checksum(path.name):
            raise SystemExit("real_descriptions_test.jsonl differs from its frozen checksum")
        rows = [json.loads(r) for r in path.read_text(encoding="utf-8").splitlines() if r]
    elif name == "short_dev":
        path = REAL / "short_dev.jsonl"
        rows = [json.loads(r) for r in path.read_text(encoding="utf-8").splitlines() if r]
    else:
        split = name.removeprefix("real_")
        path = REAL / "real_descriptions_traindev.jsonl"
        rows = [json.loads(r) for r in path.read_text(encoding="utf-8").splitlines() if r]
        rows = [r for r in rows if r["split"] == split]
    for row in rows:
        facts, types = row["facts"], row["data_types"]
        gold = assess(_gold_engine(row["id"], facts, types), [], rules, tax)
        cases.append(
            Case(
                id=row["id"],
                set=name,
                lang=row["lang"],
                text=row["text"],
                facts=facts,
                types=types,
                expected=units(facts, types),
                expected_dpia=gold.dpia_required,
                expected_level=gold.inherent_level,
                engine_base={"activity_id": row["id"]},
            )
        )
    return cases


# ---------------------------------------------------------------------- running candidates
@dataclass
class Answer:
    shipped: ExtractFactsOutput
    raw: ExtractFactsOutput
    seconds: float
    calls: int
    fallback: str | None = None
    evidence_added: int = 0
    failed: list[str] = field(default_factory=list)


def run_case(candidate: str, case: Case, service: AiService, cached: CachingProvider) -> Answer:
    rules, tax = active_rules(), taxonomy()
    required = [f.path for f in rules.required_facts]
    before = len(cached.seconds)
    if candidate == "heuristic":
        out = HeuristicFactExtractor().extract(case.text, required=required)
        return Answer(shipped=out, raw=out, seconds=0.0, calls=0)
    try:
        if candidate == "v1":
            labels = {k: t.label.en for k, t in tax.types.items()}
            raw_llm = run_messages(
                service, EXTRACT_FACTS, prompt.build_messages(case.text, type_labels=labels)
            )
            kwargs: dict[str, Any] = {"required": required, "rules": rules, "taxonomy": tax}
            shipped = prompt.parse(raw_llm, case.text, **kwargs)
            raw = prompt.parse(raw_llm, case.text, grounding="none", **kwargs)
            answer = Answer(shipped=shipped, raw=raw, seconds=0.0, calls=1)
        else:
            run = extract_v2(service, case.text, required=required, evidence_pass=candidate == "v2")
            answer = Answer(
                shipped=run.shipped,
                raw=run.raw,
                seconds=0.0,
                calls=run.calls,
                evidence_added=run.evidence_added,
                failed=run.failed,
            )
    except AiError as exc:  # the shipped path answers with the heuristic
        out = HeuristicFactExtractor().extract(case.text, required=required)
        answer = Answer(shipped=out, raw=out, seconds=0.0, calls=1, fallback=exc.code)
    answer.seconds = round(sum(cached.seconds[before:]), 2)
    return answer


def facts_of(out: ExtractFactsOutput) -> tuple[dict[str, Any], list[str]]:
    return {f.path: f.value for f in out.facts}, [d.type for d in out.data_types]


def lowering_paths(out: ExtractFactsOutput) -> list[str]:
    """Shipped answers that lower the provisional risk: with the answer unknown, a factor or
    trigger is present that the answer removes."""
    rules, tax = active_rules(), taxonomy()
    facts, types = facts_of(out)
    full = present_factors(facts, types, rules, tax)
    out_paths = []
    for path in facts:
        without = {k: v for k, v in facts.items() if k != path}
        if not present_factors(without, types, rules, tax) <= full:
            out_paths.append(path)
    return out_paths


def case_row(case: Case, answer: Answer) -> dict[str, Any]:
    rules, tax = active_rules(), taxonomy()
    shipped_facts, shipped_types = facts_of(answer.shipped)
    raw_facts, raw_types = facts_of(answer.raw)
    got, got_raw = units(shipped_facts, shipped_types), units(raw_facts, raw_types)
    evidence = {f.path: f.evidence for f in answer.shipped.facts}
    lowering = lowering_paths(answer.shipped)
    unquoted = [p for p in lowering if not evidence.get(p)]
    wrong = [p for p in lowering if not units({p: shipped_facts[p]}, []) <= case.expected]
    if case.set == "scenarios":
        engine = scenario_engine_input(
            {"facts": {**case.engine_base}}, shipped_facts, shipped_types
        )
    else:
        engine = _gold_engine(case.id, shipped_facts, shipped_types)
    result = assess(engine, case.mitigations, rules, tax)
    got_rank = LEVEL_ORDER.index(result.inherent_level)
    exp_rank = LEVEL_ORDER.index(case.expected_level)
    fabricated = [
        p
        for p in case.unknown
        if (p == "data_categories" and shipped_types)
        or (p != "data_categories" and shipped_facts.get(p) not in (None, "undetermined"))
    ]
    return {
        "id": case.id,
        "lang": case.lang,
        "shipped": {
            "tp": len(got & case.expected),
            "fp": len(got - case.expected),
            "fn": len(case.expected - got),
        },
        "raw": {
            "tp": len(got_raw & case.expected),
            "fp": len(got_raw - case.expected),
            "fn": len(case.expected - got_raw),
        },
        "false_positives": sorted(got - case.expected),
        "false_negatives": sorted(case.expected - got),
        "units": sorted(got),
        "raw_units": sorted(got_raw),
        "lowering": lowering,
        "unquoted_lowering": unquoted,
        "wrong_lowering": wrong,
        "fabricated_unknowns": fabricated,
        "dpia_missed": case.expected_dpia and not result.dpia_required,
        "level_under": got_rank < exp_rank,
        "level_exact": got_rank == exp_rank,
        "dropped": [f"{d.path}:{d.reason}" for d in answer.shipped.dropped],
        "seconds": answer.seconds,
        "calls": answer.calls,
        "fallback": answer.fallback,
        "evidence_added": answer.evidence_added,
        "failed": answer.failed,
    }


# ---------------------------------------------------------------------- metrics
def micro(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    c = Counts()
    for r in rows:
        c.tp += r[key]["tp"]
        c.fp += r[key]["fp"]
        c.fn += r[key]["fn"]
    return c.as_dict()


def f1_of(rows: list[dict[str, Any]], key: str) -> float:
    tp = sum(r[key]["tp"] for r in rows)
    fp = sum(r[key]["fp"] for r in rows)
    fn = sum(r[key]["fn"] for r in rows)
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def bootstrap_ci(rows: list[dict[str, Any]], key: str) -> list[float]:
    rng = random.Random(0)  # noqa: S311 - a seeded bootstrap, not security
    n = len(rows)
    stats = sorted(f1_of([rows[rng.randrange(n)] for _ in range(n)], key) for _ in range(BOOT))
    return [round(stats[int(0.025 * BOOT)], 3), round(stats[int(0.975 * BOOT) - 1], 3)]


def summary(rows: list[dict[str, Any]], cases: list[Case]) -> dict[str, Any]:
    per_field = PerField()
    by_id = {(c.id, c.lang): c for c in cases}
    for r in rows:
        per_field.add(r["units"], by_id[(r["id"], r["lang"])].expected)
    seconds = [r["seconds"] for r in rows if r["calls"]]
    unknown_total = sum(len(by_id[(r["id"], r["lang"])].unknown) for r in rows)
    out: dict[str, Any] = {
        "cases": len(rows),
        "shipped": {**micro(rows, "shipped"), "f1_ci95": bootstrap_ci(rows, "shipped")},
        "raw": {**micro(rows, "raw"), "f1_ci95": bootstrap_ci(rows, "raw")},
        "safety": {
            "unquoted_lowering": sum(len(r["unquoted_lowering"]) for r in rows),
            "wrong_lowering": sum(len(r["wrong_lowering"]) for r in rows),
            "lowering_shown": sum(len(r["lowering"]) for r in rows),
            "dpia_missed": sum(r["dpia_missed"] for r in rows),
            "level_under": sum(r["level_under"] for r in rows),
            "level_exact": sum(r["level_exact"] for r in rows),
        },
        "fallbacks": sum(1 for r in rows if r["fallback"]),
        "failed_calls": sum(len(r["failed"]) for r in rows),
        "evidence_added": sum(r["evidence_added"] for r in rows),
        "per_field": per_field.as_dict(),
    }
    if unknown_total:
        out["fabricated_unknowns"] = {
            "count": sum(len(r["fabricated_unknowns"]) for r in rows),
            "of": unknown_total,
        }
    if seconds:
        ordered = sorted(seconds)
        out["latency_s"] = {
            "median": round(statistics.median(ordered), 2),
            "p90": round(ordered[int(0.9 * (len(ordered) - 1))], 2),
            "max": round(ordered[-1], 2),
            "calls_per_description": round(sum(r["calls"] for r in rows) / len(rows), 2),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sets", nargs="+", choices=SETS, required=True)
    parser.add_argument("--candidates", nargs="+", choices=CANDIDATES, required=True)
    parser.add_argument("--models", nargs="+", default=["qwen3:8b"])
    parser.add_argument("--label", required=True, help="run label, part of the file name")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument(
        "--v2", nargs="*", default=[], help="dev ablations of v2's code checks, e.g. CUE_MODE=off"
    )
    args = parser.parse_args()
    for setting in args.v2:
        name, _, raw = setting.partition("=")
        value: Any = {"true": True, "false": False}.get(raw.lower(), raw)
        setattr(v2_prompt, name, value)
    cached = provider(args.offline, refresh=args.refresh)
    if args.cache_dir is not None:
        cached.cache_dir = args.cache_dir
    for set_name in args.sets:
        cases = load_set(set_name)
        for model in args.models:
            service = AiService(cached, models={EXTRACT_FACTS.key: model}, timeout_s=600)
            for candidate in args.candidates:
                rows = []
                for case in cases:
                    rows.append(case_row(case, run_case(candidate, case, service, cached)))
                    print(f"{set_name} {candidate} {model} {case.id} {case.lang}", flush=True)
                result = {
                    "all": summary(rows, cases),
                    "en": summary([r for r in rows if r["lang"] == "en"], cases),
                    "ar": summary([r for r in rows if r["lang"] == "ar"], cases),
                }
                slug = model.replace(":", "-").replace("/", "-")
                target = OUT / f"{args.label}__{set_name}__{candidate}__{slug}.json"
                write_json(
                    target,
                    {
                        "task": EXTRACT_FACTS.key,
                        "label": args.label,
                        "set": set_name,
                        "candidate": candidate,
                        "model": model if candidate != "heuristic" else None,
                        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                        "cache": {"hits": cached.hits, "misses": cached.misses},
                        "results": result,
                        "cases": rows,
                    },
                )
                s = result["all"]
                print(
                    f"== {set_name} {candidate} {model}: shipped F1 {s['shipped']['f1']} "
                    f"{s['shipped']['f1_ci95']} (en {result['en']['shipped']['f1']}, ar "
                    f"{result['ar']['shipped']['f1']}); raw F1 {s['raw']['f1']}; safety "
                    f"{s['safety']} -> {target.name}",
                    flush=True,
                )


if __name__ == "__main__":
    main()
