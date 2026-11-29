"""The pure classification pipeline: profiles in, decisions out (no database, no web stack).

    decisions = classify_columns(profiles, ClassificationContext(...))

1. Column-phase producers give evidence per column (pluggable list).
2. A preliminary type per column lets table-phase producers use sibling context; they may
   only raise a column above its preliminary PDPL category, never lower it.
3. Every piece of evidence becomes a core `Signal` (label = the PDPL category its type
   implies) and the core `Referee` decides: hard checksum floors, AI may only raise,
   strong disagreement -> more severe + review, nothing usable -> safe default + review.
4. The type is the best-supported type consistent with the referee's category; NDMO,
   flags and identifier strength follow the taxonomy (highest wins, sensitive floor).
5. A specialist's correction for the same column fingerprint overrides the machine
   (and is flagged for re-review when new, more severe evidence appears).
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Sequence

from app.core.ai.calibration import Calibrator
from app.core.ai.referee import Referee
from app.core.ai.types import Basis, Signal
from app.modules.discovery.classification.calibration import default_calibrator
from app.modules.discovery.classification.datatypes import (
    ClassificationContext,
    ColumnDecision,
    ColumnProfile,
    CorrectionMemo,
    Reason,
    SignalProducer,
    TableInfo,
    TableView,
    TypeEvidence,
    TypeScore,
)
from app.modules.discovery.classification.producers import default_producers
from app.modules.discovery.taxonomy import (
    NDMO_ORDER,
    PDPL_ORDER,
    SAFE_DEFAULT_PDPL,
    SAFE_DEFAULT_TYPE,
    derive_labels,
    max_ndmo,
    ndmo_rank,
    pdpl_rank,
    taxonomy,
)

REFEREE = Referee()
MEMORY_STALE = "memory_stale_new_evidence"
MEMORY_APPLIED = "memory_applied"
TYPE_RAISED = "pdpl_above_type"
WEAK_NON_PERSONAL = "weak_non_personal"
SINGLE_SOURCE = "single_source"
NON_PERSONAL_MIN = 0.5
DECLARED_PRODUCERS = frozenset({"lexicon", "comment"})


def _independent_support(support: Sequence[TypeEvidence]) -> bool:
    """A checksum, or a declared source (name, comment) and an observed one (values) agree.
    A model's opinion is neither: it never makes a column eligible for bulk confirmation."""
    if any(ev.hard for ev in support):
        return True
    rules = [ev for ev in support if not ev.ai]
    declared = any(ev.producer in DECLARED_PRODUCERS and ev.strength >= 0.6 for ev in rules)
    observed = any(ev.producer not in DECLARED_PRODUCERS and ev.strength >= 0.6 for ev in rules)
    return declared and observed


def _noisy_or(strengths: Iterable[float]) -> float:
    remaining = 1.0
    for s in strengths:
        remaining *= 1.0 - s
    return 1.0 - remaining


def _evidence_pdpl(ev: TypeEvidence) -> str:
    return ev.category or derive_labels(ev.type_key, ev.flags, ev.contains)[0]


def _votes_for_type(ev: TypeEvidence) -> bool:
    return ev.category is None or ev.category == derive_labels(ev.type_key, ev.flags)[0]


def type_scores(evidence: Sequence[TypeEvidence]) -> list[TypeScore]:
    """Noisy-OR support per type, with the PDPL category its evidence implies."""
    grouped: dict[str, list[TypeEvidence]] = defaultdict(list)
    for ev in evidence:
        if _votes_for_type(ev):
            grouped[ev.type_key].append(ev)
    scores = []
    for type_key, items in grouped.items():
        flags = tuple(f for ev in items for f in ev.flags)
        contains = tuple(c for ev in items for c in ev.contains)
        pdpl = derive_labels(type_key, flags, contains)[0]
        scores.append(TypeScore(type_key, round(_noisy_or(ev.strength for ev in items), 4), pdpl))
    return sorted(
        scores,
        key=lambda s: (-s.score, -pdpl_rank(s.pdpl), -ndmo_rank(taxonomy().type(s.type_key).ndmo)),
    )


def _preliminary(evidence: Sequence[TypeEvidence]) -> str:
    scores = type_scores(evidence)
    return scores[0].type_key if scores else SAFE_DEFAULT_TYPE


def _digest(evidence: Sequence[TypeEvidence]) -> str:
    strong = sorted(
        {
            (ev.type_key, ev.producer, ev.hard)
            for ev in evidence
            if not ev.ai and (ev.hard or ev.strength >= 0.7)
        }
    )
    return hashlib.sha1(repr(strong).encode(), usedforsecurity=False).hexdigest()[:16]


def _basis(chosen: str, evidence: Sequence[TypeEvidence], ai_basis: bool) -> Basis:
    backing = [ev for ev in evidence if ev.type_key == chosen]
    if ai_basis:
        return Basis.AI_SUGGESTED
    if any(ev.basis == Basis.OBSERVED for ev in backing):
        return Basis.OBSERVED
    if any(ev.basis == Basis.DECLARED for ev in backing):
        return Basis.DECLARED
    return Basis.RULE


def _reasons(
    chosen: str, evidence: Sequence[TypeEvidence], referee_reasons: Sequence[str]
) -> list[Reason]:
    ordered = sorted(evidence, key=lambda ev: (ev.type_key != chosen, -ev.hard, -ev.strength))
    out = [
        Reason(
            ev.reason_key,
            {
                **ev.params,
                "type": ev.type_key,
                "producer": ev.producer,
                "strength": ev.strength,
                "supports": ev.type_key == chosen,
            },
        )
        for ev in ordered
    ]
    out.extend(Reason(key) for key in referee_reasons)
    return out


def decide_column(
    profile: ColumnProfile,
    evidence: Sequence[TypeEvidence],
    context: ClassificationContext,
    calibrator: Calibrator,
) -> ColumnDecision:
    signals = [
        Signal(
            source=ev.source,
            label=_evidence_pdpl(ev),
            strength=ev.strength,
            hard=ev.hard,
            evidence=ev.reason_key,
        )
        for ev in evidence
    ]
    ruling = REFEREE.decide(
        signals, severity_order=PDPL_ORDER, safe_default=SAFE_DEFAULT_PDPL, calibrator=calibrator
    )
    scores = type_scores(evidence)
    label, band = ruling.label, ruling.band
    module_reasons: list[str] = []
    support = [ev for ev in evidence if _evidence_pdpl(ev) == label]
    if (
        label == "non_personal"
        and max((ev.strength for ev in support), default=0.0) < NON_PERSONAL_MIN
    ):
        # Only weak hints say "not personal": stay on the safe side until a person decides.
        label, band = SAFE_DEFAULT_PDPL, "safe_default"
        module_reasons.append(WEAK_NON_PERSONAL)
    if band == "high" and not _independent_support(support):
        # Bulk confirmation needs a checksum, or the name and the values agreeing.
        band = "review"
        module_reasons.append(SINGLE_SOURCE)
    consistent = [s for s in scores if s.pdpl == label]
    chosen = consistent[0].type_key if consistent else SAFE_DEFAULT_TYPE
    backing = [ev for ev in evidence if ev.type_key == chosen and _votes_for_type(ev)]
    flags = tuple(f for ev in backing for f in ev.flags)
    contains = tuple(sorted({c for ev in backing for c in ev.contains}))
    pdpl, all_flags, ndmo = derive_labels(chosen, flags, contains)
    extra_reasons: list[str] = module_reasons
    if pdpl_rank(label) > pdpl_rank(pdpl):
        extra_reasons.append(TYPE_RAISED)
    pdpl = label if pdpl_rank(label) > pdpl_rank(pdpl) else pdpl
    for ev in evidence:  # highest wins: hard evidence keeps its NDMO level
        if ev.hard:
            ndmo = max_ndmo(ndmo, derive_labels(ev.type_key, ev.flags, ev.contains)[2])
    if pdpl == "sensitive":
        ndmo = max_ndmo(ndmo, "secret")
    spec = taxonomy().type(chosen)
    needs_review = band != "high" or chosen == SAFE_DEFAULT_TYPE
    digest = _digest(evidence)
    reasons = _reasons(chosen, evidence, [*ruling.reasons, *extra_reasons])
    decision = ColumnDecision(
        key=profile.key,
        type_key=chosen,
        pdpl_category=pdpl,
        special_flags=all_flags,
        ndmo_level=ndmo,
        identifier_strength=spec.identifier,
        domain_key=spec.domain,
        certainty=ruling.certainty,
        band=band if chosen != SAFE_DEFAULT_TYPE else "safe_default",
        needs_review=needs_review,
        calibrated=ruling.calibrated,
        basis=_basis(chosen, evidence, ruling.basis == Basis.AI_SUGGESTED),
        reasons=tuple(reasons),
        evidence=tuple(evidence),
        signals=tuple(signals),
        alternatives=tuple(scores[:5]),
        contains=contains,
        meaning_en=spec.en,
        meaning_ar=spec.ar,
        evidence_digest=digest,
    )
    memo = context.corrections.get(profile.fingerprint or "") if profile.fingerprint else None
    return apply_memory(decision, memo) if memo is not None else decision


def apply_memory(decision: ColumnDecision, memo: CorrectionMemo) -> ColumnDecision:
    """A specialist's earlier correction wins; new, more severe hard evidence re-opens it."""
    stale = (
        pdpl_rank(decision.pdpl_category) > pdpl_rank(memo.pdpl_category)
        and bool(memo.evidence_digest)
        and memo.evidence_digest != decision.evidence_digest
        and any(ev.hard for ev in decision.evidence)
    )
    spec = taxonomy().type(memo.type_key)
    reason = Reason(
        MEMORY_STALE if stale else MEMORY_APPLIED,
        {"type": memo.type_key, "by": memo.corrected_by or "", "note": memo.reason[:200]},
    )
    return ColumnDecision(
        key=decision.key,
        type_key=memo.type_key,
        pdpl_category=memo.pdpl_category,
        special_flags=memo.special_flags,
        ndmo_level=memo.ndmo_level,
        identifier_strength=spec.identifier,
        domain_key=spec.domain,
        certainty=1.0 if not stale else decision.certainty,
        band="high" if not stale else "review",
        needs_review=stale,
        calibrated=decision.calibrated,
        basis=Basis.SPECIALIST_CONFIRMED,
        reasons=(reason, *decision.reasons),
        evidence=decision.evidence,
        signals=decision.signals,
        alternatives=decision.alternatives,
        contains=decision.contains,
        meaning_en=spec.en,
        meaning_ar=spec.ar,
        memory_applied=True,
        evidence_digest=decision.evidence_digest,
    )


def _tables(
    profiles: Sequence[ColumnProfile], context: ClassificationContext
) -> dict[str, TableView]:
    grouped: dict[str, list[ColumnProfile]] = defaultdict(list)
    for p in profiles:
        grouped[p.table_key].append(p)
    return {
        key: TableView(
            key=key,
            schema=cols[0].schema,
            name=cols[0].table,
            columns=tuple(cols),
            info=context.tables.get(key) or TableInfo(),
        )
        for key, cols in grouped.items()
    }


def collect_evidence(
    profiles: Sequence[ColumnProfile],
    context: ClassificationContext,
    producers: Sequence[SignalProducer],
) -> dict[str, list[TypeEvidence]]:
    """Run both producer phases; table context may only raise."""
    tables = _tables(profiles, context)
    column_phase = [p for p in producers if p.phase == "column"]
    table_phase = [p for p in producers if p.phase == "table"]
    evidence: dict[str, list[TypeEvidence]] = {}
    for profile in profiles:
        view = tables[profile.table_key]
        evidence[profile.key] = [
            ev for producer in column_phase for ev in producer.produce(profile, view, context)
        ]
    if not table_phase:
        return evidence
    preliminary = {key: _preliminary(items) for key, items in evidence.items()}
    by_qualified = {
        f"{p.schema}.{p.table}.{p.column}" if p.schema else f"{p.table}.{p.column}": preliminary[
            p.key
        ]
        for p in profiles
    }
    for key, view in tables.items():
        tables[key] = TableView(
            key=view.key,
            schema=view.schema,
            name=view.name,
            columns=view.columns,
            info=view.info,
            preliminary={c.key: preliminary[c.key] for c in view.columns},
            batch_preliminary=by_qualified,
        )
    for profile in profiles:
        view = tables[profile.table_key]
        floor = pdpl_rank(derive_labels(preliminary[profile.key])[0])
        for producer in table_phase:
            for ev in producer.produce(profile, view, context):
                if (
                    ev.type_key != preliminary[profile.key]
                    and pdpl_rank(_evidence_pdpl(ev)) >= floor
                ):
                    evidence[profile.key].append(ev)
    return evidence


def classify_columns(
    profiles: Sequence[ColumnProfile],
    context: ClassificationContext | None = None,
    producers: Sequence[SignalProducer] | None = None,
) -> list[ColumnDecision]:
    """Classify a batch of columns (pure: same input, same output)."""
    context = context or ClassificationContext()
    producer_list = list(producers) if producers is not None else default_producers()
    calibrator = context.calibrator or default_calibrator()
    evidence = collect_evidence(profiles, context, producer_list)
    return [decide_column(p, evidence[p.key], context, calibrator) for p in profiles]


__all__ = [
    "NDMO_ORDER",
    "PDPL_ORDER",
    "apply_memory",
    "classify_columns",
    "decide_column",
    "type_scores",
]
