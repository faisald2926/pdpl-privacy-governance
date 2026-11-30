"""Frontier reference under the Phase-8 referee (docs/evaluation-frontier.md, Phase 8).

Same answers and protocol as `frontier.py`; what changes is the product around the model:
the Phase-8 rules and the shipped safe-lowering rule (`hybrid.LoweringRule`, the one chosen on
dev for `mizan-qwen3-ft:4b-q4km` and stored in its calibrator: second opinion
`mizan-allam-ft:7b-q4km`, no self-consistency, a sensitive label never lowered, rule signals
below 0.95). Offline only:

1. the frontier model alone on every test set (`diagnostics.model_alone`);
2. its calibration, AI strength and category policy re-fitted with the Phase-8 rules on the
   three Phase-8 dev sets (`gold_dev`, `qafila_logistics`, `public_real_dev`), as v1's were;
3. rules + frontier raise-only, and with the shipped lowering rule. The lowering asks the second
   model about the frontier's own candidate columns, batched per table; those requests are read
   from the second model's harness cache (the Phase-8 runs). A set where any of them is missing is
   reported raise-only (no GPU was used to fill the gap).

Comparisons use the committed Phase-8 rows (`eval_results/phase8/`).
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any

from app.core.ai.calibration import IsotonicCalibrator
from app.modules.discovery.ai.calibration import lowering_for, slug
from app.modules.discovery.ai.prompt import ColumnAiLabel, ColumnInput, TableContext
from discovery_eval import diagnostics as diag
from discovery_eval import metrics as m
from discovery_eval.datasets import load, verify_gold_checksums, verify_real_checksums
from discovery_eval.fit import fit_model
from discovery_eval.frontier import (
    ARCHIVE_DIR,
    DISCOVERY_RESULTS,
    FRONTIER_MODEL,
    RESULTS_DIR,
    SHIPPED,
    _drop_latency,
    _rows,
    _under_flags,
    write_archive,
    write_json,
)
from discovery_eval.llm import LLM_CACHE, CachingLabeler
from discovery_eval.runner import Approach, score

LEGACY = ("gold_test", "shifa_clinic", "masar_fintech")
TESTS = (*LEGACY, "public_real_test")
DEV = ("gold_dev", "qafila_logistics", "public_real_dev")  # v1's Phase-8 calibration sets
SCOPES = (*TESTS, "pooled_411", "pooled_849")
PHASE8 = DISCOVERY_RESULTS / "phase8"
OUT = RESULTS_DIR / "phase8"
METRICS = (
    "pdpl_accuracy",
    "sensitive_recall",
    "personal_or_sensitive_recall",
    "over_flag_rate",
    "under_flag_rate",
    "type_accuracy",
    "review_share",
)

# Committed local rows of the Phase-8 runs, Phase-8 rules unless named "main".
LOCAL_RUNS = {
    "rules": PHASE8 / "final" / "rules.json",
    "v1 raise-only": PHASE8 / "final" / "rules_llm_mizan_qwen3_ft_4b_q4km_raise_only.json",
    "v1 + lowering (shipped)": PHASE8 / "final" / "rules_llm_mizan_qwen3_ft_4b_q4km.json",
    "base control raise-only": PHASE8 / "final" / "rules_llm_qwen3_base_4b_q4km.json",
    "main before Phase 8: rules + v1": PHASE8
    / "baseline"
    / "rules_llm_mizan_qwen3_ft_4b_q4km.json",
}
LOCAL_ALONE = PHASE8 / "final" / "diagnostics" / "model_alone.json"


def _scope_rows(blocks: dict[str, Any], scope: str) -> list[m.Row] | None:
    sets = {"pooled_411": LEGACY, "pooled_849": TESTS}.get(scope, (scope,))
    if any(s not in blocks for s in sets):
        return None
    rows = []
    for s in sets:
        for r in blocks[s]["rows"]:
            rows.append(m.Row.from_dict({**r, "key": f"{s}/{r['key']}"}))
    return rows


def _summ(rows: Sequence[m.Row]) -> dict[str, Any]:
    point, ci, counts = m.point(rows), m.bootstrap_ci(rows), m.counts(rows)
    return {
        "columns": len(rows),
        "metrics": {k: (round(point[k], 4) if point[k] is not None else None) for k in METRICS},
        "ci": {k: ci[k] for k in METRICS},
        "counts": {k: counts[k] for k in METRICS},
    }


def _paired(ours: Sequence[m.Row], theirs: Sequence[m.Row]) -> dict[str, Any]:
    full = m.paired_delta(ours, theirs, m.resamples(len(ours)))
    return {k: full[k] for k in METRICS}


def _table(groups: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, blocks in groups.items():
        out[name] = {}
        for scope in SCOPES:
            rows = _scope_rows(blocks, scope)
            if rows is not None:
                out[name][scope] = _summ(rows)
    return out


def _pairs(groups: dict[str, dict[str, Any]], pairs: Sequence[tuple[str, str]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for ours, theirs in pairs:
        if ours not in groups or theirs not in groups:
            continue
        block = {}
        for scope in SCOPES:
            a, b = _scope_rows(groups[ours], scope), _scope_rows(groups[theirs], scope)
            if a is not None and b is not None:
                block[scope] = _paired(a, b)
        out[f"{ours} minus {theirs}"] = block
    return out


class _Second(CachingLabeler):
    """The lowering rule's second opinion, remembering which cached answers it read (they are
    archived with the frontier answers, so the lowering rows reproduce without a GPU)."""

    used: set[str]

    def label(self, table: TableContext, columns: Sequence[ColumnInput]) -> list[ColumnAiLabel]:
        self.used.add(self._entry_path(table, columns).stem)
        return super().label(table, columns)


class _Primary(CachingLabeler):
    """The frontier's answers come from the cache only; its second opinion (the lowering rule's
    `mizan-allam-ft:7b-q4km`) may be asked live with `second_online` (a GPU job: take the
    shared GPU lock first). Off by default."""

    def __init__(self, *, second_online: bool) -> None:
        super().__init__(FRONTIER_MODEL, offline=True)
        self.second_online = second_online
        self.second_used: dict[str, set[str]] = {}

    def sibling(self, model: str) -> CachingLabeler:
        options = {**self._options, "offline": not self.second_online}
        other = _Second(model, **options)
        other.used = self.second_used.setdefault(model, set())
        return other


def archive_second_opinions(used: dict[str, set[str]]) -> None:
    """Copy the second-model answers the lowering read into `ml/eval/frontier_answers/`."""
    for model, keys in used.items():
        directory = LLM_CACHE / slug(model)
        lines = []
        for key in sorted(keys):
            path = directory / f"{key}.json"
            if path.is_file():
                lines.append({"key": key, "entry": json.loads(path.read_text(encoding="utf-8"))})
        write_archive(f"second_opinion_{slug(model)}", lines)


def restore_second_opinions() -> int:
    """Rebuild the second model's cache entries from the archive (for `restore`)."""
    n = 0
    for path in sorted(ARCHIVE_DIR.glob("second_opinion_*.jsonl")):
        model_slug = path.stem.removeprefix("second_opinion_")
        for line in path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            target = LLM_CACHE / model_slug / f"{item['key']}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_file():
                target.write_text(
                    json.dumps(item["entry"], ensure_ascii=False, indent=1), encoding="utf-8"
                )
                n += 1
    return n


def score_phase8(*, second_online: bool = False) -> dict[str, Any]:
    verify_gold_checksums()
    verify_real_checksums()
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    labeler = _Primary(second_online=second_online)
    tests = {name: load(name) for name in TESTS}

    # 1. The model alone.
    alone: dict[str, Any] = {}
    for name, ds in tests.items():
        rows, stats = diag.model_alone(ds, labeler)
        stats = {**_drop_latency(stats), "cache_misses": labeler.log.unavailable}
        alone[name] = diag.block(rows, {"ai": stats})
        print(f"alone {name}: {alone[name]['metrics']['pdpl_accuracy']}; {stats}", flush=True)

    # 2. Calibration with the Phase-8 rules on the Phase-8 dev sets (as v1's re-fit).
    labeler.log.reset()
    calibration = fit_model(FRONTIER_MODEL, [load(n) for n in DEV], labeler, save=False)
    write_json(OUT / "calibrator.json", calibration.model_dump())
    print(f"fit: strength {calibration.ai_strength}, policy {calibration.category_policy}")
    options: dict[str, Any] = {
        "strength": calibration.ai_strength,
        "calibrator": IsotonicCalibrator(calibration.isotonic()),
        "policy": calibration.category_policy,
        "agreement_band": None,
    }

    # 3. Rules + frontier: raise-only, and with the shipped lowering rule (v1's).
    rule = lowering_for(SHIPPED)
    if rule is None:
        raise RuntimeError(f"{SHIPPED} has no lowering rule in its calibrator")
    approach = Approach(f"rules+llm:{FRONTIER_MODEL}")
    raise_only: dict[str, Any] = {}
    lowering: dict[str, Any] = {}
    coverage: dict[str, Any] = {}
    for name, ds in tests.items():
        block = score(approach, ds, labeler, lowering=None, **options)
        block["ai"] = _drop_latency(block["ai"])
        raise_only[name] = block
        block = score(approach, ds, labeler, lowering=rule, **options)
        second = labeler.second
        misses = second.log.unavailable if second is not None else 0
        calls = block["ai"].get("second_calls") or 0
        block["ai"] = _drop_latency(block["ai"])
        coverage[name] = {
            "lowering_candidates": block["ai"].get("lowering_candidates"),
            "second_model_requests": calls,
            "second_model_cached": calls - misses,
            "second_model_missing": misses,
            "columns_lowered": block["ai"].get("columns_lowered"),
            "measured": misses == 0,
        }
        if misses == 0:
            lowering[name] = block
        print(
            f"{name}: raise-only {raise_only[name]['metrics']['pdpl_accuracy']}; "
            f"lowering {coverage[name]}",
            flush=True,
        )

    # 4. Comparisons with the committed Phase-8 rows.
    groups: dict[str, dict[str, Any]] = {
        label: json.loads(path.read_text(encoding="utf-8"))["datasets"]
        for label, path in LOCAL_RUNS.items()
    }
    groups["frontier raise-only"] = raise_only
    groups["frontier + lowering"] = lowering
    local_alone = json.loads(LOCAL_ALONE.read_text(encoding="utf-8"))["models"]
    alone_groups = {
        "v1 alone": local_alone[SHIPPED],
        "base control alone": local_alone["qwen3-base:4b-q4km"],
        "frontier alone": alone,
    }
    comparison = {
        "generated_at": started,
        "model": FRONTIER_MODEL,
        "lowering_rule": {
            "from": f"{SHIPPED} calibrator (dev-chosen in Phase 8)",
            "second_model": rule.second_model,
            "self_consistency": rule.self_consistency,
            "from_sensitive": rule.from_sensitive,
            "max_rule_strength": rule.max_rule_strength,
        },
        "calibration": {
            "fitted_on": list(DEV),
            "strength": calibration.ai_strength,
            "policy": calibration.category_policy,
        },
        "lowering_coverage": coverage,
        "rules_plus_model": _table(groups),
        "model_alone": _table(alone_groups),
        "paired_rules_plus_model": _pairs(
            groups,
            [
                ("frontier raise-only", "v1 raise-only"),
                ("frontier raise-only", "rules"),
                ("frontier + lowering", "v1 + lowering (shipped)"),
                ("frontier + lowering", "frontier raise-only"),
                ("frontier + lowering", "rules"),
                ("v1 + lowering (shipped)", "v1 raise-only"),
                ("v1 + lowering (shipped)", "frontier raise-only"),
            ],
        ),
        "paired_model_alone": _pairs(
            alone_groups,
            [("frontier alone", "v1 alone"), ("frontier alone", "base control alone")],
        ),
        "under_flags": {
            "frontier alone": [u for s in TESTS for u in _under_flags(_rows(alone[s]), s)],
            "frontier raise-only": [
                u for s in TESTS for u in _under_flags(_rows(raise_only[s]), s)
            ],
            "frontier + lowering": [
                u for s in lowering for u in _under_flags(_rows(lowering[s]), s)
            ],
        },
    }
    write_json(OUT / "model_alone.json", {"generated_at": started, "datasets": alone})
    write_json(
        OUT / "rules_llm_frontier_reference_raise_only.json",
        {"generated_at": started, "approach": approach.name, "datasets": raise_only},
    )
    write_json(
        OUT / "rules_llm_frontier_reference_lowering.json",
        {
            "generated_at": started,
            "approach": approach.name,
            "datasets": lowering,
            "coverage": coverage,
        },
    )
    write_json(OUT / "comparison.json", comparison)
    archive_second_opinions(labeler.second_used)
    return comparison
