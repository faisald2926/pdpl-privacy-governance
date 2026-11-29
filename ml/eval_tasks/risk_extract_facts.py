"""Evaluate `risk.extract_facts` over the 30 risk scenarios (data/scenarios/risk).

    cd backend
    uv run python ../ml/eval_tasks/risk_extract_facts.py            # calls Ollama on cache misses
    uv run python ../ml/eval_tasks/risk_extract_facts.py --offline  # cache only

Input: each scenario's `description_en` (and `description_ar`). Expected: the scenario's facts.
Approaches: no extraction (baseline), the heuristic, and each model. A model's raw answer is
scored under the three grounding policies of `prompts/extract_facts.parse` (the shipped one is
`lowering`), from the same cached response.

Field level: every fact becomes atomic units (`profiling=true`, `data_subject_categories:minors`,
`recipients.role:processor`, `data_type:health_condition`, ...), micro precision / recall.
Downstream: the module's engine runs on {name, purpose} + the suggestions taken as-is (the worst
case of a reviewer accepting everything) and is compared with the scenario's expected DPIA
decision, triggers, missing facts and inherent level.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from common import (
    BACKEND,
    MODELS,
    CachingProvider,
    Counts,
    PerField,
    load_scenarios,
    provider,
    write_json,
)

from app.core.ai.providers import AiError
from app.core.ai.service import AiService
from app.modules.risk.ai import EXTRACT_FACTS, HeuristicFactExtractor
from app.modules.risk.ai_types import ExtractFactsOutput
from app.modules.risk.engine import MitigationInput, assess
from app.modules.risk.llm import run_messages
from app.modules.risk.prompts import extract_facts as prompt
from app.modules.risk.rules import LEVEL_ORDER, active_rules
from app.modules.risk.taxonomy import taxonomy

OUT = BACKEND / "app" / "modules" / "risk" / "eval_results" / "extract_facts.json"
SCALARS = (
    "purpose_category",
    "legal_basis",
    "controller_type",
    "data_subjects_count",
    "large_scale",
    "transfers_outside_ksa",
    "retention_period",
    "automated_decisions",
    "profiling",
    "continuous_monitoring",
    "new_technology",
    "links_datasets_from_different_sources",
    "access_scope",
    "serious_harm_likely",
)
LISTS = ("data_subject_categories", "collection_sources", "transfer_countries")
POLICIES = ("lowering", "none", "all")
SHIPPED = "lowering"


def canon_retention(value: str) -> str:
    if value.startswith("P") and value.endswith("M") and value[1:-1].isdigit():
        months = int(value[1:-1])
        if months % 12 == 0:
            return f"P{months // 12}Y"
    return value


def units(facts: dict[str, Any], types: list[str]) -> set[str]:
    out: set[str] = set()
    for path in SCALARS:
        value = facts.get(path)
        if value is None:
            continue
        if path == "retention_period":
            value = canon_retention(value)
        out.add(f"{path}={json.dumps(value)}")
    for path in LISTS:
        value = facts.get(path)
        if value is None:
            continue
        if value == []:
            out.add(f"{path}=[]")
        out.update(f"{path}:{item}" for item in value)
    recipients = facts.get("recipients")
    if recipients is not None:
        if recipients == []:
            out.add("recipients=[]")
        for item in recipients:
            out.add(f"recipients.role:{item['role']}")
            if item.get("country"):
                out.add(f"recipients.country:{item['country']}")
    out.update(f"data_type:{t}" for t in types)
    return out


def expected_types(facts: dict[str, Any]) -> list[str]:
    return [c["type"] for c in facts.get("data_categories") or []]


def predicted(out: ExtractFactsOutput) -> tuple[dict[str, Any], list[str]]:
    return {f.path: f.value for f in out.facts}, [d.type for d in out.data_types]


def engine_input(sc: dict[str, Any], facts: dict[str, Any], types: list[str]) -> dict[str, Any]:
    tax = taxonomy()
    keys = ("activity_id", "activity_name", "purpose")
    base = {k: sc["facts"][k] for k in keys if k in sc["facts"]}
    merged: dict[str, Any] = {**base, **facts}
    if "data_categories" in facts:  # the oracle keeps the scenario's declared categories
        return merged
    if types:
        merged["data_categories"] = [
            {"type": t, "pdpl_category": tax.types[t].pdpl, "flags": list(tax.types[t].flags)}
            for t in types
        ]
    return merged


class Block:
    """Metrics of one approach x language (x policy)."""

    def __init__(self) -> None:
        self.fields = Counts()
        self.per_field = PerField()
        self.fabricated = 0
        self.unknown_total = 0
        self.dpia_correct = 0
        self.dpia_missed = 0
        self.dpia_over = 0
        self.triggers = Counts()
        self.missing = Counts()
        self.level_exact = 0
        self.level_under = 0
        self.level_over = 0
        self.cases = 0
        self.fallbacks: Counter[str] = Counter()
        self.dropped: Counter[str] = Counter()
        self.rows: list[dict[str, Any]] = []

    def add(self, sc: dict[str, Any], facts: dict[str, Any], types: list[str]) -> dict[str, Any]:
        rules, tax = active_rules(), taxonomy()
        expected = units(dict(sc["facts"].items()), expected_types(sc["facts"]))
        got = units(facts, types)
        self.fields.add(got, expected)
        self.per_field.add(got, expected)
        unknown = [p for p in sc["expected_missing_fields"] if p != "purpose"]
        fabricated = [
            p
            for p in unknown
            if (p == "data_categories" and types)
            or (p != "data_categories" and facts.get(p) not in (None, "undetermined"))
        ]
        self.unknown_total += len(unknown)
        self.fabricated += len(fabricated)
        mitigations = [
            MitigationInput(id=m["id"], evidenced=m["evidenced"]) for m in sc.get("mitigations", [])
        ]
        result = assess(engine_input(sc, facts, types), mitigations, rules, tax)
        if result.dpia_required == sc["expected_dpia_required"]:
            self.dpia_correct += 1
        elif sc["expected_dpia_required"]:
            self.dpia_missed += 1
        else:
            self.dpia_over += 1
        self.triggers.add(set(result.dpia_triggers), set(sc["expected_dpia_triggers"]))
        self.missing.add(set(result.missing_fields), set(sc["expected_missing_fields"]))
        got_rank = LEVEL_ORDER.index(result.inherent_level)
        exp_rank = LEVEL_ORDER.index(sc["expected_inherent_level"])
        self.level_exact += got_rank == exp_rank
        self.level_under += got_rank < exp_rank
        self.level_over += got_rank > exp_rank
        self.cases += 1
        row = {
            "id": sc["id"],
            "false_positives": sorted(got - expected),
            "false_negatives": sorted(expected - got),
            "fabricated_unknowns": fabricated,
            "dpia_required": result.dpia_required,
            "inherent_level": result.inherent_level,
        }
        self.rows.append(row)
        return row

    def as_dict(self, *, with_rows: bool) -> dict[str, Any]:
        n = self.cases or 1
        out: dict[str, Any] = {
            "cases": self.cases,
            "fields": self.fields.as_dict(),
            "per_field": self.per_field.as_dict(),
            "fabricated_unknowns": {
                "count": self.fabricated,
                "of": self.unknown_total,
                "rate": round(self.fabricated / self.unknown_total, 3)
                if self.unknown_total
                else None,
            },
            "downstream": {
                "dpia_required_accuracy": round(self.dpia_correct / n, 3),
                "dpia_missed": self.dpia_missed,
                "dpia_over_called": self.dpia_over,
                "dpia_triggers": self.triggers.as_dict(),
                "missing_fields": self.missing.as_dict(),
                "inherent_level_exact": round(self.level_exact / n, 3),
                "inherent_level_under": self.level_under,
                "inherent_level_over": self.level_over,
            },
            "fallbacks": dict(self.fallbacks),
            "dropped": dict(self.dropped),
        }
        if with_rows:
            out["cases_detail"] = self.rows
        return out


def text_of(sc: dict[str, Any], lang: str) -> str | None:
    return sc.get(f"description_{lang}")


def run_model(
    model: str, lang: str, scenarios: list[dict[str, Any]], cached: CachingProvider
) -> dict[str, Any]:
    """One model x language: the raw answer once, scored under every grounding policy."""
    rules, tax = active_rules(), taxonomy()
    required = [f.path for f in rules.required_facts]
    labels = {k: t.label.en for k, t in tax.types.items()}
    service = AiService(cached, models={EXTRACT_FACTS.key: model}, timeout_s=600)
    blocks = {policy: Block() for policy in POLICIES}
    before = len(cached.seconds)
    for sc in scenarios:
        text = text_of(sc, lang)
        if not text:
            continue
        messages = prompt.build_messages(text, type_labels=labels)
        try:
            raw = run_messages(service, EXTRACT_FACTS, messages)
        except AiError as exc:
            # The shipped path falls back to the heuristic: score exactly that.
            out = HeuristicFactExtractor().extract(text, required=required)
            for block in blocks.values():
                block.fallbacks[exc.code] += 1
                block.add(sc, *predicted(out))
            continue
        for policy, block in blocks.items():
            out = prompt.parse(
                raw, text, required=required, rules=rules, taxonomy=tax, grounding=policy
            )
            block.dropped.update(d.reason for d in out.dropped)
            block.add(sc, *predicted(out))
        print(f"{model} {lang} {sc['id']} done", flush=True)
    entry: dict[str, Any] = {
        policy: block.as_dict(with_rows=policy == SHIPPED) for policy, block in blocks.items()
    }
    seconds = cached.seconds[before:]
    if seconds:
        entry["latency_s"] = {
            "median": statistics.median(seconds),
            "max": max(seconds),
            "calls": len(seconds),
        }
    return entry


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="use cached answers only")
    parser.add_argument("--models", nargs="*", default=list(MODELS))
    parser.add_argument(
        "--refresh", action="store_true", help="ask the models again and overwrite the cache"
    )
    args = parser.parse_args()

    scenarios = load_scenarios("risk")
    required = [f.path for f in active_rules().required_facts]
    cached = provider(args.offline, refresh=args.refresh)
    results: dict[str, Any] = {}

    oracle = Block()
    baseline = Block()
    for sc in scenarios:
        oracle.add(sc, dict(sc["facts"]), expected_types(sc["facts"]))
        baseline.add(sc, {}, [])
    results["oracle_expected_facts"] = oracle.as_dict(with_rows=False)
    results["baseline_no_extraction"] = baseline.as_dict(with_rows=False)

    heuristic: dict[str, Any] = {}
    for lang in ("en", "ar"):
        block = Block()
        for sc in scenarios:
            text = text_of(sc, lang)
            if text:
                block.add(sc, *predicted(HeuristicFactExtractor().extract(text, required=required)))
        heuristic[lang] = block.as_dict(with_rows=True)
    results["heuristic"] = heuristic

    for model in args.models:
        results[model] = {lang: run_model(model, lang, scenarios, cached) for lang in ("en", "ar")}

    write_json(
        OUT,
        {
            "task": EXTRACT_FACTS.key,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "scenarios": len(scenarios),
            "input": "description_en / description_ar of each scenario (no title)",
            "shipped_grounding_policy": SHIPPED,
            "cache": {"hits": cached.hits, "misses": cached.misses, "changed": cached.changed},
            "results": results,
        },
    )
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
