"""The hybrid pass: rules first, the model second (batched per table), the referee last.

    decisions, report = classify_hybrid(profiles, context, plan)

1. The rules producers run and the referee decides each column (rules calibrator).
2. Selective invocation (default): only columns *not* in the `high` band are sent to the
   model; `mode="all"` sends every column. Columns whose specialist correction applies are
   never sent. Batches hold at most `plan.batch_size` columns of one table.
3. Each answer becomes one AI evidence (`LlmColumnProducer`) and the column is decided again
   with the active model's calibrator. The core referee only lets AI *raise* the category;
   on top of it this pass keeps the rules' NDMO level and flags as a floor, and never lets
   an AI answer take a column below what the rules alone decide (the safe default included).
4. No answer for a selected column (AI off, unreachable, timeout, invalid output) means no
   AI signal and the reason `ai_unavailable`: the rules decide, and a column with no usable
   rule signal stays at the safe default. After `plan.max_failures` consecutive
   unavailable calls the pass stops calling the model.
5. Optional, per model (`plan.agreement_band`, chosen on dev data only and stored in the
   model's calibrator artifact): a column whose model answer *agrees* with the rules'
   decision (category, and type unless the band matches the category only) and whose
   certainty reaches the band's threshold becomes eligible for bulk confirmation (`high`).
   A human still confirms it; a model raise never qualifies. Off unless the artifact says so.
6. Optional, per model (`plan.lowering`, Phase 8, chosen on dev data only and stored in the
   model's calibrator artifact): the safe-lowering rule (`LoweringRule`). The model may move
   a column *below* the rules' category only when it is confident, an independent second
   opinion agrees, no hard or value evidence points to personal data and no correction
   applies; the lowered column always stays in the review band with the reason
   `ai_lowered`. Off unless the artifact says so.

Pure apart from the labeler: no database, no web stack (the evaluation harness calls it).
"""

from __future__ import annotations

import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from app.core.ai.calibration import AgreementFeatures, Calibrator, DefaultCalibrator
from app.core.ai.providers import AiError, AiUnavailableError
from app.core.ai.referee import Reason as RefereeReason
from app.core.ai.types import Basis, Signal
from app.modules.discovery.ai.producer import (
    AI_ABSTAINED,
    AI_LEVELS_KEPT,
    AI_UNAVAILABLE,
    CATEGORY_POLICY,
    CategoryPolicy,
    LlmColumnProducer,
    answer_category,
)
from app.modules.discovery.ai.prompt import (
    DEFAULT_BATCH,
    ColumnAiLabel,
    ColumnInput,
    TableContext,
    plan_batches,
)
from app.modules.discovery.classification.calibration import default_calibrator
from app.modules.discovery.classification.datatypes import (
    ClassificationContext,
    ColumnDecision,
    ColumnProfile,
    Reason,
    SignalProducer,
    TableView,
    TypeEvidence,
)
from app.modules.discovery.classification.gazetteers import FIRST_NAMES
from app.modules.discovery.classification.pipeline import collect_evidence, decide_column
from app.modules.discovery.classification.producers import default_producers
from app.modules.discovery.classification.text import norm_ar
from app.modules.discovery.taxonomy import (
    SAFE_DEFAULT_TYPE,
    derive_labels,
    max_ndmo,
    ndmo_rank,
    pdpl_rank,
    taxonomy,
)

Mode = Literal["selective", "all"]
AI_AGREEMENT_HIGH = "ai_agreement_high"
AI_LOWERED = "ai_lowered"
# Rule evidence observed in the values that points to personal data blocks a lowering:
# checksums (hard), value patterns, PII found inside text, and value-shape identifiers.
OBSERVED_PERSONAL_PRODUCERS = frozenset({"checksum", "pattern", "content"})
VALUE_SHAPE_IDENTIFIERS = frozenset({"ip_address", "device_id"})
# A lowered column whose model type does not fit the target category takes the best-supported
# type of that category, or this one.
SAFE_TYPE_BY_CATEGORY = {"non_personal": "internal_reference", "personal": SAFE_DEFAULT_TYPE}
Status = Literal["off", "ok", "partial", "unavailable"]
Progress = Callable[[float], None]


class ColumnLabeler(Protocol):
    """Answers for one batch of one table; raises `AiError` when it cannot."""

    @property
    def model(self) -> str: ...

    def label(
        self, table: TableContext, columns: Sequence[ColumnInput]
    ) -> Sequence[ColumnAiLabel]: ...


@dataclass(frozen=True)
class AgreementBand:
    """When a model's agreement may make a column eligible for bulk confirmation.

    Chosen per model on dev data only (never on test) and stored in its calibrator artifact:
    the model's answer must support the same category as the decision (and the same type when
    `match="type"`), the rules must already hold that category (an AI raise never qualifies),
    there must be no strong disagreement, and the certainty (the model's calibrator) must be
    at least `min_certainty`.
    """

    min_certainty: float
    match: Literal["type", "category"] = "type"

    def qualifies(
        self, final: ColumnDecision, rules: ColumnDecision, evidence: TypeEvidence
    ) -> bool:
        if final.band == "high" or rules.band == "safe_default":
            return False
        if final.type_key == SAFE_DEFAULT_TYPE or final.pdpl_category != rules.pdpl_category:
            return False
        if any(r.key == RefereeReason.STRONG_DISAGREEMENT for r in final.reasons):
            return False
        category = evidence.category or derive_labels(evidence.type_key, evidence.flags)[0]
        if category != final.pdpl_category:
            return False
        if self.match == "type" and evidence.type_key != final.type_key:
            return False
        return final.certainty >= self.min_certainty

    def apply(
        self, final: ColumnDecision, rules: ColumnDecision, evidence: TypeEvidence
    ) -> ColumnDecision:
        if not self.qualifies(final, rules, evidence):
            return final
        out = replace(final, band="high", needs_review=False)
        return _with_reason(out, AI_AGREEMENT_HIGH, model=evidence.rule)


def lowering_blocked(rules: ColumnDecision) -> str | None:
    """Why the rules' decision may not be lowered by a model (None: it may be considered).

    Hard evidence (a checksum), personal data observed in the values (a value pattern, PII
    inside text, a value-shape identifier such as an IP or MAC address) and a specialist's
    correction (correction memory) always win over a model."""
    if rules.memory_applied:
        return "memory"
    for ev in rules.evidence:
        if ev.ai:
            continue
        if ev.hard:
            return "hard"
        category = ev.category or derive_labels(ev.type_key, ev.flags, ev.contains)[0]
        if ev.producer in OBSERVED_PERSONAL_PRODUCERS and category != "non_personal":
            return "observed"
        if ev.producer == "profile" and ev.type_key in VALUE_SHAPE_IDENTIFIERS:
            return "value_shape"
    return None


@dataclass(frozen=True)
class LoweringRule:
    """When a model may LOWER the rules' PDPL category (Phase 8, the safe-lowering rule).

    Chosen per model on dev data only and stored in its calibrator artifact. Every condition
    must hold:
    1. the model is confident: its answer is coherent (the stated category is the one its type
       and flags imply) and supports a category below the rules';
    2. an independent second opinion agrees: `second_model` (another fine-tuned model) and/or
       `self_consistency` (the same model, asked again about the column in another batch)
       supports a category no higher than the target;
    3. `lowering_blocked` finds nothing: no checksum, no value pattern or PII in the values, no
       value-shape identifier, no correction memory;
    4. a sensitive rules label is lowered only if `from_sensitive`, and then only to personal;
    5. the strongest rule signal for the rules' category is below `max_rule_strength`.
    The lowered decision always stays in the review band (never eligible for bulk
    confirmation) and carries the reason `ai_lowered`.
    """

    second_model: str | None = None
    self_consistency: bool = False
    from_sensitive: bool = False
    max_rule_strength: float = 1.0

    def __post_init__(self) -> None:
        if self.second_model is None and not self.self_consistency:
            raise ValueError("a lowering needs a second opinion (second_model or self_consistency)")

    def target(self, rules: ColumnDecision, evidence: TypeEvidence) -> str | None:
        """The category the model's answer would lower `rules` to, or None."""
        stated = evidence.category or derive_labels(evidence.type_key, evidence.flags)[0]
        if evidence.category is not None:  # stated category and type disagree: not confident
            return None
        if pdpl_rank(stated) >= pdpl_rank(rules.pdpl_category):
            return None
        if lowering_blocked(rules) is not None:
            return None
        if rules.pdpl_category == "sensitive":
            if not self.from_sensitive:
                return None
            stated = "personal"
        strongest = max(
            (
                s.strength
                for s in rules.signals
                if not s.is_ai and s.label == rules.pdpl_category and s.strength >= 0.2
            ),
            default=0.0,
        )
        if strongest >= self.max_rule_strength:
            return None
        return stated

    @staticmethod
    def agrees(opinion: str | None, target: str) -> bool:
        return opinion is not None and pdpl_rank(opinion) <= pdpl_rank(target)


@dataclass(frozen=True)
class AiPlan:
    """How (and whether) the AI pass runs. `labeler=None` means rules-only."""

    labeler: ColumnLabeler | None = None
    mode: Mode = "selective"
    batch_size: int = DEFAULT_BATCH
    strength: float = 0.5
    calibrator: Calibrator | None = None  # the active model's calibrator for the final pass
    off_reason: str | None = None  # why there is no labeler, e.g. "ai_disabled"
    max_failures: int = 3
    only: frozenset[str] | None = None  # evaluation: restrict the model to these columns
    policy: CategoryPolicy = CATEGORY_POLICY  # how an answer's category is read (producer.py)
    agreement_band: AgreementBand | None = None  # per model, chosen on dev; None = off
    lowering: LoweringRule | None = None  # per model, chosen on dev; None = raise-only
    second_labeler: ColumnLabeler | None = None  # the lowering rule's second model

    @property
    def model(self) -> str | None:
        return self.labeler.model if self.labeler is not None else None


@dataclass
class AiPassReport:
    status: Status = "off"
    model: str | None = None
    mode: Mode = "selective"
    reason: str | None = None
    columns_total: int = 0
    columns_selected: int = 0
    columns_answered: int = 0
    columns_raised: int = 0
    lowering_candidates: int = 0
    columns_lowered: int = 0
    second_calls: int = 0
    calls: int = 0
    failed_calls: int = 0
    invalid_calls: int = 0
    skipped_calls: int = 0
    seconds: float = 0.0
    latencies: list[float] = field(default_factory=list)
    errors: Counter[str] = field(default_factory=Counter)
    calibrator: str = ""
    calibrated: bool = False
    calibrated_for: str | None = None  # "rules", the model, or None (uncalibrated)
    strength: float | None = None

    def as_dict(self) -> dict[str, Any]:
        lat = sorted(self.latencies)
        return {
            "status": self.status,
            "model": self.model,
            "mode": self.mode,
            "reason": self.reason,
            "columns_total": self.columns_total,
            "columns_selected": self.columns_selected,
            "columns_answered": self.columns_answered,
            "columns_raised": self.columns_raised,
            "lowering_candidates": self.lowering_candidates,
            "columns_lowered": self.columns_lowered,
            "second_calls": self.second_calls,
            "calls": self.calls,
            "failed_calls": self.failed_calls,
            "invalid_calls": self.invalid_calls,
            "skipped_calls": self.skipped_calls,
            "seconds": round(self.seconds, 2),
            "latency_mean_s": round(statistics.fmean(lat), 2) if lat else None,
            "latency_p50_s": round(lat[len(lat) // 2], 2) if lat else None,
            "latency_p95_s": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 2)
            if lat
            else None,
            "errors": dict(self.errors),
            "calibrator": self.calibrator,
            "calibrated": self.calibrated,
            "calibrated_for": self.calibrated_for,
            "strength": self.strength,
        }


# ------------------------------------------------------------------ prompt inputs
def is_given_name(word: str) -> bool:
    """A known given name (Arabic or Latin script), used to tag names inside free text."""
    return len(word) > 2 and norm_ar(word) in FIRST_NAMES


def column_input(profile: ColumnProfile) -> ColumnInput:
    return ColumnInput(
        name=profile.column,
        data_type=profile.data_type,
        comment=profile.comment,
        is_primary_key=profile.is_primary_key,
        is_foreign_key=profile.is_foreign_key,
        references=profile.references,
        null_rate=profile.null_rate,
        distinct_ratio=profile.distinct_ratio,
        values=profile.values,
    )


def table_context(columns: Sequence[ColumnProfile], context: ClassificationContext) -> TableContext:
    first = columns[0]
    info = context.tables.get(first.table_key)
    return TableContext(
        name=first.table,
        schema=first.schema,
        columns=tuple(c.column for c in columns),
        comment=info.comment if info else None,
        row_count=(info.row_count if info and info.row_count is not None else first.row_count),
        source=context.source_name,
    )


# ------------------------------------------------------------------ the pass
def _selected(plan: AiPlan, profile: ColumnProfile, rules: ColumnDecision) -> bool:
    if plan.only is not None and profile.key not in plan.only:
        return False
    if rules.memory_applied and not rules.needs_review:
        return False  # a specialist already decided this column
    return plan.mode == "all" or rules.band != "high"


def _with_reason(decision: ColumnDecision, key: str, **params: str | None) -> ColumnDecision:
    reason = Reason(key, {k: v for k, v in params.items() if v is not None})
    return replace(decision, reasons=(*decision.reasons, reason))


def _batches(
    targets: Sequence[ColumnProfile],
    profiles: Sequence[ColumnProfile],
    context: ClassificationContext,
    size: int,
) -> list[tuple[TableContext, list[ColumnProfile]]]:
    """Per table, the selected columns in batches (neighbours = every column of the table)."""
    by_table: dict[str, list[ColumnProfile]] = defaultdict(list)
    for profile in profiles:
        by_table[profile.table_key].append(profile)
    wanted: dict[str, list[ColumnProfile]] = defaultdict(list)
    for profile in targets:
        wanted[profile.table_key].append(profile)
    batches: list[tuple[TableContext, list[ColumnProfile]]] = []
    for table_key, columns in wanted.items():
        tctx = table_context(by_table[table_key], context)
        by_name = {c.column: c for c in columns}
        for batch in plan_batches(tctx, [column_input(c) for c in columns], size):
            batches.append((tctx, [by_name[c.name] for c in batch]))
    return batches


def _ask(
    labeler: ColumnLabeler,
    batches: Sequence[tuple[TableContext, list[ColumnProfile]]],
    plan: AiPlan,
    report: AiPassReport,
    progress: Progress | None,
) -> tuple[dict[str, ColumnAiLabel], dict[str, str]]:
    """Call the labeler per batch. Returns answers and, per unanswered column, why."""
    answers: dict[str, ColumnAiLabel] = {}
    missing: dict[str, str] = {}
    consecutive = 0
    started = time.monotonic()
    for index, (tctx, batch) in enumerate(batches):
        error: str | None = None
        if consecutive >= plan.max_failures:
            report.skipped_calls += 1
            error = "ai_stopped_after_failures"
        else:
            call_started = time.monotonic()
            report.calls += 1
            try:
                labels = labeler.label(tctx, [column_input(p) for p in batch])
            except AiUnavailableError as exc:
                consecutive += 1
                report.failed_calls += 1
                error = exc.code
            except AiError as exc:  # invalid output: the next call may still work
                consecutive = 0
                report.invalid_calls += 1
                error = exc.code
            else:
                consecutive = 0
                report.latencies.append(time.monotonic() - call_started)
                by_name = {p.column: p for p in batch}
                for label in labels:
                    if label.column in by_name:
                        answers[by_name[label.column].key] = label
        if error is not None:
            report.errors[error] += 1
        for profile in batch:
            if profile.key not in answers:
                missing[profile.key] = error or "ai_invalid_output"
        if progress is not None:
            progress((index + 1) / len(batches))
    report.seconds = time.monotonic() - started
    return answers, missing


def _ai_signal(evidence: TypeEvidence) -> Signal:
    return Signal(
        source=evidence.source,
        label=evidence.category
        or derive_labels(evidence.type_key, evidence.flags, evidence.contains)[0],
        strength=evidence.strength,
        hard=False,
        evidence=evidence.reason_key,
    )


def merge(base: ColumnDecision, hybrid: ColumnDecision, evidence: TypeEvidence) -> ColumnDecision:
    """Raise-only on every label: category, NDMO level and flags never drop below `base`
    (the rules-only decision with the same calibrator)."""
    if pdpl_rank(hybrid.pdpl_category) < pdpl_rank(base.pdpl_category):
        return replace(
            base,
            evidence=(*base.evidence, evidence),
            signals=(*base.signals, _ai_signal(evidence)),
            reasons=(*base.reasons, Reason(RefereeReason.AI_LOWER_IGNORED)),
        )
    flags = tuple(sorted(set(hybrid.special_flags) | set(base.special_flags)))
    ndmo = max_ndmo(hybrid.ndmo_level, base.ndmo_level)
    if flags == hybrid.special_flags and ndmo == hybrid.ndmo_level:
        return hybrid
    kept = ndmo_rank(ndmo) > ndmo_rank(hybrid.ndmo_level) or flags != hybrid.special_flags
    out = replace(hybrid, special_flags=flags, ndmo_level=ndmo)
    return _with_reason(out, AI_LEVELS_KEPT) if kept else out


def classify_hybrid(  # noqa: PLR0915 - one pass, in order
    profiles: Sequence[ColumnProfile],
    context: ClassificationContext | None = None,
    plan: AiPlan | None = None,
    producers: Sequence[SignalProducer] | None = None,
    progress: Progress | None = None,
) -> tuple[list[ColumnDecision], AiPassReport]:
    """Classify a batch of columns with the rules and, if `plan.labeler` is set, the model."""
    context = context or ClassificationContext()
    plan = plan or AiPlan()
    producer_list = list(producers) if producers is not None else default_producers()
    rules_calibrator = context.calibrator or default_calibrator()
    evidence = collect_evidence(profiles, context, producer_list)
    rules = {p.key: decide_column(p, evidence[p.key], context, rules_calibrator) for p in profiles}
    report = AiPassReport(
        model=plan.model,
        mode=plan.mode,
        columns_total=len(profiles),
        calibrator=rules_calibrator.name,
        calibrated=rules_calibrator.calibrated,
        calibrated_for="rules" if rules_calibrator.calibrated else None,
    )
    targets = [p for p in profiles if _selected(plan, p, rules[p.key])]
    report.columns_selected = len(targets)
    if plan.labeler is None or not targets:
        report.status = "off" if plan.labeler is None else "ok"
        report.reason = plan.off_reason
        keys = {p.key for p in targets} if plan.off_reason else set()
        return [
            _with_reason(rules[p.key], AI_UNAVAILABLE, error=plan.off_reason)
            if p.key in keys
            else rules[p.key]
            for p in profiles
        ], report

    batches = _batches(targets, profiles, context, plan.batch_size)
    answers, missing = _ask(plan.labeler, batches, plan, report, progress)
    report.strength = plan.strength
    if not answers:
        report.status = "unavailable"
        report.reason = report.errors.most_common(1)[0][0] if report.errors else None
        return [
            _with_reason(rules[p.key], AI_UNAVAILABLE, error=missing.get(p.key), model=plan.model)
            if p.key in missing
            else rules[p.key]
            for p in profiles
        ], report

    report.status = "ok" if not missing else "partial"
    calibrator = plan.calibrator or DefaultCalibrator()
    report.calibrator = calibrator.name
    report.calibrated = calibrator.calibrated
    report.calibrated_for = plan.labeler.model if calibrator.calibrated else None
    producer = LlmColumnProducer(
        answers, model=plan.labeler.model, strength=plan.strength, policy=plan.policy
    )
    decisions: list[ColumnDecision] = []
    candidates: dict[str, tuple[str, TypeEvidence]] = {}  # key -> (target category, AI evidence)
    for profile in profiles:
        base = decide_column(profile, evidence[profile.key], context, calibrator)
        if profile.key in missing:
            decisions.append(
                _with_reason(base, AI_UNAVAILABLE, error=missing[profile.key], model=plan.model)
            )
            continue
        if profile.key not in answers:
            decisions.append(base)
            continue
        produced = list(producer.produce(profile, _no_table(profile), context))
        if not produced:
            decisions.append(_with_reason(base, AI_ABSTAINED, model=plan.model))
            report.columns_answered += 1
            continue
        hybrid = decide_column(profile, [*evidence[profile.key], *produced], context, calibrator)
        final = merge(base, hybrid, produced[0])
        if plan.agreement_band is not None:
            final = plan.agreement_band.apply(final, rules[profile.key], produced[0])
        report.columns_answered += 1
        report.columns_raised += pdpl_rank(final.pdpl_category) > pdpl_rank(
            rules[profile.key].pdpl_category
        )
        if plan.lowering is not None:
            target = plan.lowering.target(final, produced[0])
            if target is not None:
                candidates[profile.key] = (target, produced[0])
        decisions.append(final)
    if plan.lowering is not None and candidates:
        report.lowering_candidates = len(candidates)
        decisions = _apply_lowering(
            plan, profiles, context, decisions, candidates, targets, calibrator, report
        )
    return decisions, report


# ------------------------------------------------------------------ safe lowering (Phase 8)
def _opinions(
    labeler: ColumnLabeler | None,
    targets: Sequence[ColumnProfile],
    profiles: Sequence[ColumnProfile],
    context: ClassificationContext,
    plan: AiPlan,
    *,
    reverse: bool = False,
) -> tuple[dict[str, ColumnAiLabel], int]:
    """Answers of `labeler` for the candidate columns, batched per table (in reverse order
    for the self-consistency view). Failures only mean no second opinion (no lowering)."""
    if labeler is None or not targets:
        return {}, 0
    ordered = list(reversed(targets)) if reverse else list(targets)
    out: dict[str, ColumnAiLabel] = {}
    calls = 0
    for tctx, batch in _batches(ordered, profiles, context, plan.batch_size):
        calls += 1
        try:
            labels = labeler.label(tctx, [column_input(p) for p in batch])
        except AiError:
            continue
        by_name = {p.column: p for p in batch}
        for label in labels:
            if label.column in by_name:
                out[by_name[label.column].key] = label
    return out, calls


def _category(label: ColumnAiLabel | None, policy: CategoryPolicy) -> str | None:
    if label is None or label.type_key == SAFE_DEFAULT_TYPE:
        return None
    return answer_category(label, policy)


def _original_batches(
    targets: Sequence[ColumnProfile],
    profiles: Sequence[ColumnProfile],
    context: ClassificationContext,
    size: int,
    selected: Sequence[ColumnProfile],
) -> dict[str, tuple[str, ...]]:
    """Per column, the columns of the batch it was first asked in (to tell whether the
    self-consistency view is a different prompt)."""
    out: dict[str, tuple[str, ...]] = {}
    for _, batch in _batches(selected, profiles, context, size):
        names = tuple(p.key for p in batch)
        for p in batch:
            out[p.key] = names
    return {p.key: out.get(p.key, ()) for p in targets}


def _apply_lowering(
    plan: AiPlan,
    profiles: Sequence[ColumnProfile],
    context: ClassificationContext,
    decisions: list[ColumnDecision],
    candidates: dict[str, tuple[str, TypeEvidence]],
    selected: Sequence[ColumnProfile],
    calibrator: Calibrator,
    report: AiPassReport,
) -> list[ColumnDecision]:
    rule = plan.lowering
    if rule is None:
        return decisions
    targets = [p for p in profiles if p.key in candidates]
    second: dict[str, ColumnAiLabel] = {}
    if rule.second_model is not None:
        second, calls = _opinions(plan.second_labeler, targets, profiles, context, plan)
        report.second_calls += calls
    again: dict[str, ColumnAiLabel] = {}
    same_prompt: set[str] = set()
    if rule.self_consistency:
        again, calls = _opinions(plan.labeler, targets, profiles, context, plan, reverse=True)
        report.calls += calls
        first = _original_batches(targets, profiles, context, plan.batch_size, selected)
        view = _original_batches(
            targets, profiles, context, plan.batch_size, list(reversed(targets))
        )
        same_prompt = {k for k in first if first[k] == view.get(k)}
    out = []
    for decision in decisions:
        if decision.key not in candidates:
            out.append(decision)
            continue
        target, ai_ev = candidates[decision.key]
        opinions = [target]
        if rule.second_model is not None:
            opinion = _category(second.get(decision.key), plan.policy)
            if not rule.agrees(opinion, target):
                out.append(decision)
                continue
            opinions.append(opinion or target)
        if rule.self_consistency:
            opinion = _category(again.get(decision.key), plan.policy)
            if decision.key in same_prompt or not rule.agrees(opinion, target):
                out.append(decision)
                continue
            opinions.append(opinion or target)
        lowered_to = max(opinions, key=pdpl_rank)  # the most protective agreeing opinion
        if pdpl_rank(lowered_to) >= pdpl_rank(decision.pdpl_category):
            out.append(decision)
            continue
        out.append(_lowered(decision, ai_ev, lowered_to, rule, calibrator, plan.model))
        report.columns_lowered += 1
    return out


def _lowered(
    decision: ColumnDecision,
    ai_ev: TypeEvidence,
    target: str,
    rule: LoweringRule,
    calibrator: Calibrator,
    model: str | None,
) -> ColumnDecision:
    """The decision lowered to `target`: the model's type when it implies `target`, else the
    best-supported type of that category; always in the review band."""
    if derive_labels(ai_ev.type_key, ai_ev.flags)[0] == target:
        type_key, flags = ai_ev.type_key, ai_ev.flags
    else:
        consistent = [s.type_key for s in decision.alternatives if s.pdpl == target] or [
            SAFE_TYPE_BY_CATEGORY[target]
        ]
        type_key, flags = consistent[0], ()
    pdpl, all_flags, ndmo = derive_labels(type_key, flags)
    spec = taxonomy().type(type_key)
    usable = [s for s in decision.signals if s.hard or s.strength >= 0.2]
    strong_other = any(
        (s.hard or s.strength >= 0.7) and s.label != target for s in usable if not s.is_ai
    )
    features = AgreementFeatures.from_signals(usable, target, strong_disagreement=strong_other)
    certainty = round(min(max(calibrator.probability(features), 0.0), 0.89), 4)
    reasons = tuple(r for r in decision.reasons if r.key != RefereeReason.AI_LOWER_IGNORED)
    second = rule.second_model or ""
    reason = Reason(
        AI_LOWERED,
        {
            "model": model or ai_ev.rule,
            "second": second if second else "self",
            "from": decision.pdpl_category,
            "to": target,
        },
    )
    return replace(
        decision,
        type_key=type_key,
        pdpl_category=pdpl if pdpl_rank(pdpl) >= pdpl_rank(target) else target,
        special_flags=all_flags,
        ndmo_level=ndmo,
        identifier_strength=spec.identifier,
        domain_key=spec.domain,
        certainty=certainty,
        band="review",
        needs_review=True,
        basis=Basis.AI_SUGGESTED,
        reasons=(*reasons, reason),
        meaning_en=spec.en,
        meaning_ar=spec.ar,
    )


def _no_table(profile: ColumnProfile) -> TableView:
    """The LLM producer reads only its stored answers, not the table view."""
    return TableView(key=profile.table_key, schema=profile.schema, name=profile.table, columns=())


__all__ = [
    "AI_AGREEMENT_HIGH",
    "AI_LOWERED",
    "AgreementBand",
    "AiPassReport",
    "AiPlan",
    "ColumnLabeler",
    "LoweringRule",
    "classify_hybrid",
    "column_input",
    "is_given_name",
    "lowering_blocked",
    "merge",
    "table_context",
]
