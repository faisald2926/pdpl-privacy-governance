"""`risk.explain`: a plain-language bilingual explanation built only from the engine's result.

Pure functions only. The model sees the computed result (levels, the factors that are present,
DPIA triggers, safeguards, missing facts) and nothing about the activity's people or records.
`parse` keeps a point only when every rule id it names (in `factor_ids` or in its text) is in the
result; the summary is kept only when it names no foreign rule id and no level other than the
inherent or residual one. Otherwise the deterministic template summary is used.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Annotated

from pydantic import Field, WithJsonSchema, create_model

from app.core.i18n import LocalizedText
from app.modules.risk.ai_types import ExplainOutput
from app.modules.risk.engine import EngineResult
from app.modules.risk.llm import LlmOutput, Message
from app.modules.risk.rules import RiskRules

RULE_ID = re.compile(r"\b(?:SEV-A?\d+|LIK-\d+|DPIA-T\d+|MIT-[A-Z]+(?:-[A-Z]+)*|RISK-P-\d+)\b")
MAX_POINTS = 8


class LlmPoint(LlmOutput):
    factor_ids: list[str] = Field(max_length=4, description="Ids from the result this explains")
    en: str = Field(max_length=500)
    ar: str = Field(max_length=500)


class ExplainLlm(LlmOutput):
    summary_en: str = Field(max_length=500)
    summary_ar: str = Field(max_length=500)
    points: list[LlmPoint] = Field(default_factory=list, max_length=MAX_POINTS)


SYSTEM = """You explain the result of a privacy risk assessment to a business user who is not \
a lawyer. Write plain English and plain Modern Standard Arabic. Answer with one JSON object.

Rules:
1. Use only the result below. Do not add risks, factors, safeguards, laws, numbers or advice \
that are not listed.
2. Never change a level: the inherent and residual levels are final.
3. summary: one or two sentences with the residual level and the main reason.
4. points: up to 6 short points. Each explains one or more listed items and puts their ids in \
factor_ids (for example "LIK-03" or "MIT-ENCRYPTION", or a missing fact such as \
"retention_period"). Items marked "assumed" are counted only because the answer is unknown: \
say so.
5. The Arabic text says the same as the English text."""


def _rule_texts(rules: RiskRules) -> dict[str, LocalizedText]:
    texts: dict[str, LocalizedText] = {}
    for floor in rules.severity.floors:
        texts[floor.id] = floor.explanation
    for agg in rules.severity.aggravating:
        texts[agg.id] = agg.explanation
    for factor in rules.likelihood.factors:
        texts[factor.id] = factor.explanation
    for trigger in rules.dpia_triggers:
        texts[trigger.id] = trigger.explanation
    for mitigation in rules.mitigations:
        texts[mitigation.id] = mitigation.title
    return texts


def allowed_ids(result: EngineResult) -> set[str]:
    """Everything an explanation may refer to: present factors, triggers, safeguards and
    missing facts of this result."""
    return {
        *result.severity_factors,
        *result.likelihood_factors,
        *result.dpia_triggers,
        *result.applied_mitigations,
        *(m.id for m in result.ignored_mitigations),
        *result.missing_fields,
    }


def result_block(result: EngineResult, rules: RiskRules) -> str:
    """The minimised view of the result the model sees (English rule texts only)."""
    texts = _rule_texts(rules)
    assumed = set(result.assumptions)

    def line(rule_id: str) -> str:
        text = texts.get(rule_id)
        flag = " [assumed: the answer is unknown]" if rule_id in assumed else ""
        return f"  - {rule_id}: {text.en if text else rule_id}{flag}"

    def level(key: str) -> str:
        return rules.risk_label(key).en

    parts = [
        f"Inherent level (before safeguards): {level(result.inherent_level)} "
        f"(severity {result.severity} of 4, likelihood {result.likelihood} of 4, "
        f"{result.likelihood_points} likelihood points)",
        f"Residual level (after safeguards): {level(result.residual_level)} "
        f"(severity {result.severity_after}, likelihood {result.likelihood_after})",
        f"Review priority: {result.priority}",
        "Written DPIA required: " + ("yes" if result.dpia_required else "no"),
    ]
    sections: list[tuple[str, Sequence[str]]] = [
        ("DPIA triggers", result.dpia_triggers),
        ("Severity factors", result.severity_factors),
        ("Likelihood factors", result.likelihood_factors),
        ("Safeguards applied", result.applied_mitigations),
    ]
    for title, ids in sections:
        parts.append(f"{title}:" if ids else f"{title}: none")
        parts.extend(line(i) for i in ids)
    if result.ignored_mitigations:
        parts.append("Safeguards not applied:")
        reasons = {
            "no_evidence": "no evidence attached",
            "not_relevant": "does not address a present factor",
            "unknown_mitigation": "not in the catalogue",
        }
        for item in result.ignored_mitigations:
            name = texts.get(item.id)
            parts.append(
                f"  - {item.id}: {name.en if name else item.id} ({reasons.get(item.reason)})"
            )
    if result.missing_fields:
        labels = {f.path: f.en for f in rules.required_facts}
        parts.append("Missing facts (the final assessment is blocked until answered):")
        parts.extend(f"  - {p}: {labels.get(p, p)}" for p in result.missing_fields)
    return "\n".join(parts)


def build_messages(result: EngineResult, rules: RiskRules) -> list[Message]:
    return [
        {"role": "system", "content": SYSTEM},
        {
            "role": "user",
            "content": f"Result:\n{result_block(result, rules)}\n\nReturn the JSON object.",
        },
    ]


# ---------------------------------------------------------------------- v2 (Phase 8)
# The model gets the exact ids it may cite (with their texts) and a per-result schema whose
# `factor_ids` can only hold those ids and needs at least one, so a point can no longer cite a
# foreign or invented id, or none. The text check of `parse` is unchanged.
SYSTEM_V2 = """You explain the result of a privacy risk assessment to a business user who is \
not a lawyer. Write plain English and plain Modern Standard Arabic. Answer with one JSON object.

Rules:
1. Use only the result below. Do not add risks, factors, safeguards, laws, numbers or advice \
that are not listed.
2. summary_en / summary_ar: one or two sentences with the residual level and the main reason. \
Name no other level than the two given under "Level words", and use the words low, medium, high \
and very high (منخفض، متوسط، مرتفع، مرتفع جداً) only for those levels, never for anything else: \
say "likely" (مرجح) for a likelihood and "serious" (جسيم) for a severity.
3. points: up to 6 short points. Each explains one or more of the allowed ids and lists them in \
factor_ids. Items marked "assumed" are counted only because the answer is unknown: say so.
4. Never write an id, a code or a rule number inside the text of a point or of the summary: \
ids go only in factor_ids. Describe the item in words instead.
5. The Arabic text says the same as the English text."""


def allowed_lines(result: EngineResult, rules: RiskRules) -> list[str]:
    """`<id>: <text>` for every id the explanation may cite, in a stable order."""
    texts = _rule_texts(rules)
    labels = {f.path: f.en for f in rules.required_facts}
    out = []
    for rule_id in sorted(allowed_ids(result)):
        text = texts.get(rule_id)
        if text is not None:
            out.append(f"  - {rule_id}: {text.en}")
        else:
            out.append(f"  - {rule_id}: missing fact ({labels.get(rule_id, rule_id)})")
    return out


def build_messages_v2(result: EngineResult, rules: RiskRules) -> list[Message]:
    inherent, residual = (
        rules.risk_label(result.inherent_level),
        rules.risk_label(result.residual_level),
    )
    words = (
        f'Level words: residual "{residual.en}" / "{residual.ar}"; inherent "{inherent.en}" / '
        f'"{inherent.ar}".'
    )
    allowed = "\n".join(allowed_lines(result, rules)) or "  (none)"
    user = (
        f"Result:\n{result_block(result, rules)}\n\n{words}\n\n"
        f"Allowed ids for factor_ids (cite nothing else):\n{allowed}\n\nReturn the JSON object."
    )
    return [{"role": "system", "content": SYSTEM_V2}, {"role": "user", "content": user}]


def contract_for(result: EngineResult) -> type[ExplainLlm]:
    """`ExplainLlm` whose points can cite only this result's ids (at least one, at most 4)."""
    ids = sorted(allowed_ids(result))
    if not ids:
        return create_model(
            "ExplainLlm",
            __base__=ExplainLlm,
            points=(list[LlmPoint], Field(default_factory=list, max_length=0)),
        )
    item = Annotated[str, WithJsonSchema({"type": "string", "enum": ids})]
    point = create_model(
        "LlmPoint",
        __base__=LlmPoint,
        factor_ids=(list[item], Field(min_length=1, max_length=4)),
    )
    return create_model(
        "ExplainLlm",
        __base__=ExplainLlm,
        points=(list[point], Field(default_factory=list, max_length=6)),
    )


def _labels(rules: RiskRules, locale: str) -> dict[str, str]:
    keys = ("low", "medium", "high", "very_high")
    return {k: rules.risk_label(k).get("ar" if locale == "ar" else "en").casefold() for k in keys}


def levels_consistent(text: str, allowed: Collection[str], labels: Mapping[str, str]) -> bool:
    """Every level label named in `text` is one of the `allowed` level keys."""
    remaining = text.casefold()
    for key, label in sorted(labels.items(), key=lambda kv: -len(kv[1])):
        if label and re.search(rf"(?<!\w){re.escape(label)}(?!\w)", remaining):
            if key not in allowed:
                return False
            remaining = re.sub(rf"(?<!\w){re.escape(label)}(?!\w)", " ", remaining)
    return True


def foreign_ids(text: str, allowed: set[str]) -> set[str]:
    return {m for m in RULE_ID.findall(text) if m not in allowed}


def parse(
    out: ExplainLlm, result: EngineResult, rules: RiskRules, *, fallback_summary: LocalizedText
) -> ExplainOutput:
    allowed = allowed_ids(result)
    points: list[LocalizedText] = []
    cited: list[str] = []
    dropped = 0
    for point in out.points[:MAX_POINTS]:
        ids = [i.strip() for i in point.factor_ids if i.strip()]
        en, ar = point.en.strip(), point.ar.strip()
        if (
            not ids
            or not en
            or not ar
            or any(i not in allowed for i in ids)
            or foreign_ids(f"{en} {ar}", allowed)
        ):
            dropped += 1
            continue
        points.append(LocalizedText(en=en, ar=ar))
        cited.extend(i for i in ids if i not in cited)
    levels = {result.inherent_level, result.residual_level}
    summary_en, summary_ar = out.summary_en.strip(), out.summary_ar.strip()
    summary_ok = (
        bool(summary_en and summary_ar)
        and not foreign_ids(f"{summary_en} {summary_ar}", allowed)
        and levels_consistent(summary_en, levels, _labels(rules, "en"))
        and levels_consistent(summary_ar, levels, _labels(rules, "ar"))
    )
    if not summary_ok:
        dropped += 1
    summary = LocalizedText(en=summary_en, ar=summary_ar) if summary_ok else fallback_summary
    return ExplainOutput(
        summary=summary, points=points, engine="model", cited=cited, dropped=dropped
    )
