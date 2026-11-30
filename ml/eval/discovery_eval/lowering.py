"""Phase 8: choose a model's safe-lowering rule on the dev sets ONLY (never on test).

For every candidate `LoweringRule` (second opinion, self-consistency, whether a soft
sensitive label may go down to personal, the strongest rule signal a lowering may overrule)
the hybrid pass runs on the dev sets with the model's own calibrator, strength and policy.
A candidate is admissible only if, pooled over the dev sets and on each dev set,
sensitive recall and personal-or-sensitive recall are at least those of the rules alone
(the constraint the team set). Among admissible candidates (and "off": raise-only) the best
pooled dev PDPL accuracy wins; ties go to fewer lowered columns, then to no second model
(cheaper), then to the stricter rule. The choice and the whole grid are stored in the
model's calibrator artifact (`lowering`).
"""

from __future__ import annotations

import functools
import operator
import time
from collections.abc import Sequence
from typing import Any

from app.modules.discovery.ai.calibration import LoweringSpec, load_artifact, save_artifact
from app.modules.discovery.ai.hybrid import LoweringRule
from discovery_eval import metrics as m
from discovery_eval.datasets import Dataset
from discovery_eval.llm import CachingLabeler
from discovery_eval.runner import Approach, decide, rows_for

STRENGTHS = (0.75, 0.85, 0.95, 1.01)
CRITERION = (
    "dev only: sensitive recall and personal-or-sensitive recall >= rules alone, pooled and "
    "on each dev set; then best pooled dev PDPL accuracy; ties: fewer lowered columns, no "
    "second model, stricter rule"
)


def candidates(
    second_models: Sequence[str],
    *,
    self_options: Sequence[bool] = (True, False),
    from_sensitive_options: Sequence[bool] = (True, False),
    self_only: bool = True,
) -> list[LoweringRule | None]:
    """Most permissive first, so the second opinions are generated once and then cached."""
    out: list[LoweringRule | None] = [None]
    seconds: list[str | None] = [*second_models, *([None] if self_only else [])]
    for from_sensitive in from_sensitive_options:
        for strength in sorted(STRENGTHS, reverse=True):
            for second in seconds:
                for self_check in self_options:
                    if second is None and not self_check:
                        continue
                    out.append(
                        LoweringRule(
                            second_model=second,
                            self_consistency=self_check,
                            from_sensitive=from_sensitive,
                            max_rule_strength=strength,
                        )
                    )
    return out


def _describe(rule: LoweringRule | None) -> dict[str, Any]:
    if rule is None:
        return {"lowering": "off"}
    return {
        "second_model": rule.second_model,
        "self_consistency": rule.self_consistency,
        "from_sensitive": rule.from_sensitive,
        "max_rule_strength": rule.max_rule_strength,
    }


def _rates(rows: Sequence[m.Row]) -> dict[str, float]:
    p = m.point(rows)
    return {
        k: round(p[k] or 0.0, 4)
        for k in (
            "pdpl_accuracy",
            "sensitive_recall",
            "personal_or_sensitive_recall",
            "over_flag_rate",
            "under_flag_rate",
            "type_accuracy",
        )
    }


def fit_lowering(
    model: str,
    sets: Sequence[Dataset],
    labeler: CachingLabeler,
    second_models: Sequence[str],
    *,
    second_only: bool = False,
    save: bool = True,
    plan_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`second_only` (Phase 8, candidate D): only a second model, no self-consistency, and a
    sensitive label is never lowered (`from_sensitive` off); `save=False` leaves the model's
    calibrator untouched and only returns the selection. `plan_options` (strength, calibrator,
    policy) replace the model's stored calibration, for a model without a calibrator artifact
    (a reference model fitted beside its results); by default the stored one is used."""
    if any(ds.split == "test" for ds in sets):
        raise ValueError("refusing to choose a lowering rule on a test set")
    rules_rows: dict[str, list[m.Row]] = {}
    for ds in sets:
        decisions, _, _ = decide(Approach("rules"), ds, None)
        rules_rows[ds.name] = rows_for(ds, decisions)
    floor = {
        name: _rates(rows)
        for name, rows in {
            **rules_rows,
            "pooled": functools.reduce(operator.iadd, rules_rows.values(), []),
        }.items()
    }
    approach = Approach(f"rules+llm:{model}")
    grid: list[dict[str, Any]] = []
    best: tuple[tuple[float, ...], LoweringRule | None, dict[str, Any]] | None = None
    grid_options: dict[str, Any] = (
        {"self_options": (False,), "from_sensitive_options": (False,), "self_only": False}
        if second_only
        else {}
    )
    for rule in candidates(second_models, **grid_options):
        per_set: dict[str, list[m.Row]] = {}
        lowered = 0
        for ds in sets:
            decisions, report, _ = decide(
                approach, ds, labeler, lowering=rule, agreement_band=None, **(plan_options or {})
            )
            per_set[ds.name] = rows_for(ds, decisions)
            lowered += report.columns_lowered
        pooled = functools.reduce(operator.iadd, per_set.values(), [])
        rates = {name: _rates(rows) for name, rows in {**per_set, "pooled": pooled}.items()}
        admissible = all(
            rates[n]["sensitive_recall"] >= floor[n]["sensitive_recall"]
            and rates[n]["personal_or_sensitive_recall"] >= floor[n]["personal_or_sensitive_recall"]
            for n in rates
        )
        entry = {
            **_describe(rule),
            "admissible": admissible,
            "lowered": lowered,
            "dev": rates,
        }
        grid.append(entry)
        print(f"  {_describe(rule)} admissible={admissible} lowered={lowered} {rates['pooled']}")
        if not admissible:
            continue
        key = (
            rates["pooled"]["pdpl_accuracy"],
            -lowered,
            0.0 if rule is None or rule.second_model is None else -1.0,
            -(rule.max_rule_strength if rule else 0.0),
            0.0 if rule is None or not rule.from_sensitive else -1.0,
        )
        if best is None or key > best[0]:
            best = (key, rule, entry)
    if best is None:  # "off" (raise-only) is admissible by construction unless raises hurt
        raise ValueError("no admissible candidate, not even raise-only")
    _, chosen, entry = best
    selection = {
        "criterion": CRITERION,
        "sets": [ds.name for ds in sets],
        "rules_alone": floor,
        "chosen": entry,
        "grid": grid,
        "chosen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    if not save:
        return selection
    artifact = load_artifact(model)
    if artifact is None:
        raise ValueError(f"{model} has no calibrator: run `fit` first")
    artifact.lowering = (
        None if chosen is None else LoweringSpec(**_describe(chosen), selection=selection)
    )
    if chosen is None:
        artifact.selection["lowering"] = selection
    save_artifact(artifact)
    return selection
