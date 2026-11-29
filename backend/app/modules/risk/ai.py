"""AI layer of the Risk module: two registered tasks, model-backed with a heuristic fallback.

* `risk.extract_facts`: free-text description of an activity (Arabic or English) -> suggested
  facts (risk-facts.schema.json) + a missing list.
* `risk.explain`: a plain-language bilingual explanation built only from the engine's result.

`ModelFactExtractor` and `ModelExplainer` call the local model through the platform's
`AiService` (model per task from the platform settings, JSON schema enforced by Ollama's
`format`, temperature 0); prompts and parsing live in `prompts/`. When AI is off, times out or
answers outside the contract, the clearly marked heuristics below answer instead, and the output
says why (`fallback_reason`).

Whatever comes back is a *suggestion* (basis `ai_suggested`, with the model's name): a person
confirms it. Until then the engine ignores a suggested answer (unknown counts as present, so a
suggestion can never lower the provisional risk) and the final assessment stays blocked.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from app.core.ai.providers import AiError
from app.core.ai.service import AiService
from app.core.ai.tasks import AiTask, ai_tasks
from app.core.i18n import LocalizedText, l10n
from app.modules.risk.ai_types import (
    ExplainOutput,
    ExtractFactsOutput,
    SuggestedDataType,
    SuggestedFact,
)
from app.modules.risk.engine import EngineResult
from app.modules.risk.llm import ai_connected, run_messages
from app.modules.risk.prompts import explain as explain_prompt
from app.modules.risk.prompts import extract_facts as extract_prompt
from app.modules.risk.prompts import extract_facts_v2 as v2_prompt
from app.modules.risk.rules import RiskRules, active_rules
from app.modules.risk.taxonomy import taxonomy

__all__ = [
    "EXPLAIN",
    "EXTRACT_FACTS",
    "ExplainOutput",
    "ExtractFactsOutput",
    "ModelExplainer",
    "ModelFactExtractor",
    "SuggestedDataType",
    "SuggestedFact",
    "explainer",
    "fact_extractor",
]

# Qwen3 8B since Phase 7 (docs/evaluation-ai-tasks.md, rerun on the 30 risk scenarios): fewer
# explanation points citing a factor outside the result (9% against 27%) and no template
# fallback (0 against 5 of 30); shipped fact suggestions with a higher F1 in both languages and
# no unsafe downstream error, like ALLaM. It is also the model the assistant and the notes keep
# loaded, so opening an assessment no longer swaps models on an 8 GB GPU. ALLaM stays selectable.
DEFAULT_MODEL = "qwen3:8b"
ALTERNATIVE_MODEL = "iKhalid/ALLaM:7b"
# Prompt pipelines (docs/evaluation-ai-tasks.md, Phase 8): v1 = one prompt for every field;
# v2 = grouped extraction + code checks + evidence pass / per-result explanation contract.
# Phase 8 test run, under the rule written before it (ml/eval_tasks/risk_real/DECISION_RULE.md):
# explain v2 dropped 0 of 136 points to the grounding check (v1: 29 of 171) and ships. Extraction
# v2 raised the shipped F1 (0.168 -> 0.306 on the scenarios, 0.327 -> 0.632 on the real test set)
# but, with every suggestion accepted as-is, under-estimated one inherent level on the real set
# (v1: none), which the rule does not allow: v1 stays the default and v2 is opt-in.
Pipeline = Literal["v1", "v2"]
EXTRACT_PIPELINE: Pipeline = "v1"
EXPLAIN_PIPELINE: Pipeline = "v2"

EXTRACT_FACTS = ai_tasks.register(
    AiTask(
        key="risk.extract_facts",
        module="risk",
        name=l10n("Extract activity facts", "استخراج حقائق النشاط"),
        default_model=DEFAULT_MODEL,
        output=extract_prompt.contract_with_types(list(taxonomy().types)),
    )
)
EXPLAIN = ai_tasks.register(
    AiTask(
        key="risk.explain",
        module="risk",
        name=l10n("Explain a risk assessment", "شرح تقييم المخاطر"),
        default_model=DEFAULT_MODEL,
        output=explain_prompt.ExplainLlm,
    )
)


class FactExtractor(Protocol):
    def extract(self, text: str, *, required: Sequence[str]) -> ExtractFactsOutput: ...


class Explainer(Protocol):
    def explain(self, result: EngineResult, rules: RiskRules) -> ExplainOutput: ...


# ---------------------------------------------------------------------- heuristic extractor
@dataclass(frozen=True)
class _Cue:
    pattern: re.Pattern[str]
    path: str
    value: Any


def _cue(words: str, path: str, value: Any) -> _Cue:
    return _Cue(re.compile(words, re.IGNORECASE), path, value)


_FACT_CUES: tuple[_Cue, ...] = (
    _cue(
        r"\b(marketing|campaign|promotion|offers?)\b|تسويق|حمل(ة|ات)|عروض",
        "purpose_category",
        "marketing",
    ),
    _cue(
        r"\b(payroll|salar(y|ies)|employee|staff|hr)\b|رواتب|موظف",
        "purpose_category",
        "employment_hr",
    ),
    _cue(r"\b(analytics|segment\w*|dashboard)\b|تحليل|تقسيم", "purpose_category", "analytics"),
    _cue(
        r"\b(personali[sz]\w*|recommend\w*)\b|تخصيص|توصيات",
        "purpose_category",
        "profiling_personalisation",
    ),
    _cue(
        r"\b(cctv|camera|surveillance|security)\b|كاميرا|مراقبة أمنية",
        "purpose_category",
        "security_fraud_prevention",
    ),
    _cue(
        r"\b(deliver\w*|shipping|support|ticket\w*)\b|توصيل|شحن|دعم|تذاكر",
        "purpose_category",
        "service_delivery",
    ),
    _cue(r"\bcustomers?\b|عملاء|العميل", "data_subject_categories", ["customers"]),
    _cue(
        r"\b(employees?|staff|drivers?)\b|موظفين|الموظف|سائق",
        "data_subject_categories",
        ["employees"],
    ),
    _cue(r"\b(child(ren)?|minors?|kids)\b|أطفال|قاصر", "data_subject_categories", ["minors"]),
    _cue(
        r"\b(cctv|tracking|track\w*|real[- ]time location|monitor\w*)\b|تتبع|مراقبة",
        "continuous_monitoring",
        True,
    ),
    _cue(
        r"\b(profil\w*|segment\w*|personali[sz]\w*|recommend\w*)\b|تنميط|تخصيص|توصيات",
        "profiling",
        True,
    ),
    _cue(
        (
            r"\b(face recognition|ai model|machine learning|new "
            r"technolog\w*)\b|التعرف على الوجه|ذكاء اصطناعي"
        ),
        "new_technology",
        True,
    ),
    _cue(
        r"\b(combine[sd]?|link(s|ed|ing)?|merge[sd]?|enrich\w*)\b|ربط|دمج",
        "links_datasets_from_different_sources",
        True,
    ),
    _cue(
        (
            r"\b(outside the kingdom|abroad|ireland|united "
            r"states|europe|eu region)\b|خارج المملكة|أيرلندا"
        ),
        "transfers_outside_ksa",
        True,
    ),
    _cue(r"\bautomat\w* decision|قرار(ات)? آلي", "automated_decisions", "assistive"),
)
_TYPE_CUES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(words, re.IGNORECASE), type_key)
    for words, type_key in (
        (r"\b(gps|geolocation|location|lat(itude)?|coordinates)\b|موقع|إحداثيات", "geolocation"),
        (r"\be-?mail\b|بريد", "email"),
        (r"\b(phone|mobile|sms)\b|جوال|هاتف|رسائل نصية", "phone"),
        (r"\bnames?\b|اسم|أسماء", "full_name"),
        (r"\b(national id|iqama|id number)\b|هوية|إقامة", "national_id"),
        (r"\b(salar(y|ies)|wages?|pay)\b|راتب|رواتب", "salary_income"),
        (r"\b(iban|bank account)\b|آيبان|حساب بنكي", "iban"),
        (r"\b(health|medical|illness|sick)\b|صحي|مرض|طبي", "health_condition"),
        (r"\b(purchase\w*|orders?|basket)\b|مشتريات|طلبات", "purchase_history"),
        (r"\bloyalty\b|ولاء", "loyalty_points"),
        (r"\b(device|app usage|push token)\b|جهاز", "device_id"),
        (r"\b(browsing|clicks?|behaviou?r|app events?)\b|سلوك|تصفح", "online_behavior"),
        (r"\b(cctv|camera|video|footage|images?)\b|كاميرا|تسجيلات|صور", "photo"),
        (r"\b(face recognition|fingerprint|biometric)\b|بصمة|التعرف على الوجه", "biometric"),
        (r"\b(child(ren)?|minors?|kids)\b|أطفال|قاصر", "minor_indicator"),
        (r"\b(ticket\w*|free[- ]text|comments?|notes?)\b|تذاكر|ملاحظات", "free_text_personal"),
    )
)
_COUNT = re.compile(
    r"(\d[\d,\.]*)\s*(k|thousand|million|m)?\s*(customers|users|employees|people|members|عميل|مستخدم|موظف)",
    re.IGNORECASE,
)
_RETENTION = re.compile(r"(\d+)\s*(years?|months?|سنة|سنوات|أشهر|شهر)", re.IGNORECASE)


def _count(text: str) -> int | None:
    match = _COUNT.search(text)
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    unit = (match.group(2) or "").lower()
    if unit in ("k", "thousand"):
        number *= 1_000
    elif unit in ("m", "million"):
        number *= 1_000_000
    return int(number)


def _retention(text: str) -> str | None:
    match = _RETENTION.search(text)
    if not match:
        return None
    unit = match.group(2).lower()
    return f"P{match.group(1)}{'M' if unit.startswith(('month', 'أشهر', 'شهر')) else 'Y'}"


class HeuristicFactExtractor:
    """Keyword cues in English and Arabic. Clearly a placeholder: every suggestion has 0.4-0.5
    confidence and must be confirmed by a person."""

    def extract(self, text: str, *, required: Sequence[str]) -> ExtractFactsOutput:
        facts: dict[str, SuggestedFact] = {}
        for cue in _FACT_CUES:
            match = cue.pattern.search(text)
            if not match:
                continue
            existing = facts.get(cue.path)
            if (
                existing is not None
                and isinstance(existing.value, list)
                and isinstance(cue.value, list)
            ):
                merged = list(dict.fromkeys([*existing.value, *cue.value]))
                facts[cue.path] = existing.model_copy(update={"value": merged})
            elif existing is None:
                facts[cue.path] = SuggestedFact(
                    path=cue.path, value=cue.value, confidence=0.5, evidence=match.group(0)
                )
        count = _count(text)
        if count is not None:
            facts["data_subjects_count"] = SuggestedFact(
                path="data_subjects_count", value=count, confidence=0.5, evidence=str(count)
            )
        retention = _retention(text)
        if retention is not None:
            facts["retention_period"] = SuggestedFact(
                path="retention_period", value=retention, confidence=0.4, evidence=retention
            )
        types: dict[str, SuggestedDataType] = {}
        for pattern, type_key in _TYPE_CUES:
            match = pattern.search(text)
            if match and type_key not in types:
                types[type_key] = SuggestedDataType(
                    type=type_key, confidence=0.5, evidence=match.group(0)
                )
        found = set(facts) | ({"data_categories"} if types else set())
        if text.strip():
            found.add("purpose")
        return ExtractFactsOutput(
            facts=list(facts.values()),
            data_types=list(types.values()),
            missing=[p for p in required if p not in found],
            engine="heuristic",
        )


# ---------------------------------------------------------------------- heuristic explainer
class TemplateExplainer:
    """Builds the explanation from the rules' own templates (deterministic, no model)."""

    def explain(self, result: EngineResult, rules: RiskRules) -> ExplainOutput:
        from app.modules.risk.explain import inherent_explanation, residual_explanation

        points: list[LocalizedText] = [inherent_explanation(result, rules)]
        if result.applied_mitigations:
            points.append(residual_explanation(result, rules))
        if result.dpia_required:
            points.append(
                LocalizedText(
                    en=f"A written DPIA is required ({', '.join(result.dpia_triggers)}).",
                    ar=f"يلزم تقييم أثر مكتوب ({'، '.join(result.dpia_triggers)}).",
                )
            )
        if result.assumptions:
            points.append(
                LocalizedText(
                    en=f"{len(result.assumptions)} factor(s) are assumed present until answered.",
                    ar=f"{len(result.assumptions)} عامل يُفترض قيامه حتى تتم الإجابة.",
                )
            )
        if result.missing_fields:
            points.append(
                LocalizedText(
                    en="The final assessment is blocked until the missing facts are answered.",
                    ar="التقييم النهائي موقوف حتى تُستكمل الحقائق الناقصة.",
                )
            )
        return ExplainOutput(
            summary=template_summary(result, rules), points=points, engine="heuristic"
        )


def template_summary(result: EngineResult, rules: RiskRules) -> LocalizedText:
    residual = rules.risk_label(result.residual_level)
    return LocalizedText(
        en=f"Residual risk is {residual.en.lower()}; review priority {result.priority}.",
        ar=f"المخاطر المتبقية {residual.ar}؛ أولوية المراجعة {result.priority}.",
    )


# ---------------------------------------------------------------------- model-backed
@dataclass
class V2Run:
    """One run of extraction pipeline v2: what ships, the raw answers (no grounding, for the
    evaluation only), the groups whose call failed and the quotes the evidence pass added."""

    shipped: ExtractFactsOutput
    raw: ExtractFactsOutput
    failed: list[str]
    evidence_added: int
    calls: int


def _with_output(task: AiTask[Any], output: type[BaseModel]) -> AiTask[Any]:
    """The task with a per-call contract (same key, so the same per-task model setting)."""
    return replace(task, output=output)


def v2_type_labels() -> dict[str, str]:
    """Personal-data taxonomy types offered to the model (not `unknown`, not non-personal)."""
    return {
        key: t.label.en
        for key, t in taxonomy().types.items()
        if key != "unknown" and t.pdpl != "non_personal"
    }


def extract_v2(
    service: AiService, text: str, *, required: Sequence[str], evidence_pass: bool = True
) -> V2Run:
    """Pipeline v2 (`prompts/extract_facts_v2.py`). Raises `AiError` when every group call
    failed; a failed group or evidence pass only leaves its fields unanswered."""
    rules, tax = active_rules(), taxonomy()
    labels = v2_type_labels()
    answers: dict[str, BaseModel] = {}
    failed: list[str] = []
    errors: list[AiError] = []
    for group in v2_prompt.GROUPS:
        contract = v2_prompt.GROUP_CONTRACTS.get(group.key) or v2_prompt.types_group_with(
            list(labels)
        )
        messages = v2_prompt.group_messages(group, text, type_labels=labels)
        try:
            answers[group.key] = run_messages(
                service, _with_output(EXTRACT_FACTS, contract), messages
            )
        except AiError as exc:
            failed.append(f"{group.key}:{exc.code}")
            errors.append(exc)
    if not answers:
        raise errors[0]
    calls = len(v2_prompt.GROUPS)
    merged = v2_prompt.merge(answers, text)
    raw = v2_prompt.finish(
        merged, text, required=required, rules=rules, taxonomy=tax, grounding="none"
    )
    shipped = v2_prompt.finish(merged, text, required=required, rules=rules, taxonomy=tax)
    added = 0
    claims = {
        path: v2_prompt.claim(path, merged.values[path])
        for path in v2_prompt.needs_evidence(shipped)
        if path in merged.values
    }
    if evidence_pass and claims:
        calls += 1
        try:
            found = run_messages(
                service,
                _with_output(EXTRACT_FACTS, v2_prompt.evidence_contract(list(claims))),
                v2_prompt.evidence_messages(text, claims),
            )
        except AiError as exc:
            failed.append(f"evidence:{exc.code}")
        else:
            added = v2_prompt.add_evidence(merged, found, text)
            if added:
                shipped = v2_prompt.finish(
                    merged, text, required=required, rules=rules, taxonomy=tax
                )
    return V2Run(shipped=shipped, raw=raw, failed=failed, evidence_added=added, calls=calls)


class ModelFactExtractor:
    """`risk.extract_facts` with the local model; the heuristic answers when the model cannot."""

    def __init__(
        self,
        service: AiService,
        fallback: FactExtractor | None = None,
        *,
        pipeline: str | None = None,
    ) -> None:
        self.service = service
        self.fallback = fallback or HeuristicFactExtractor()
        self.pipeline = pipeline or EXTRACT_PIPELINE

    @property
    def model(self) -> str:
        return self.service.model_for(EXTRACT_FACTS)

    def extract(self, text: str, *, required: Sequence[str]) -> ExtractFactsOutput:
        if self.pipeline == "v2":
            try:
                run = extract_v2(self.service, text, required=required)
            except AiError as exc:
                out = self.fallback.extract(text, required=required)
                return out.model_copy(update={"fallback_reason": exc.code})
            return run.shipped.model_copy(update={"model": self.model})
        types = taxonomy().types
        messages = extract_prompt.build_messages(
            text, type_labels={key: t.label.en for key, t in types.items()}
        )
        try:
            raw = run_messages(self.service, EXTRACT_FACTS, messages)
        except AiError as exc:
            out = self.fallback.extract(text, required=required)
            return out.model_copy(update={"fallback_reason": exc.code})

        parsed = extract_prompt.parse(
            raw,
            text,
            required=required,
            rules=active_rules(),
            taxonomy=taxonomy(),
        )
        return parsed.model_copy(update={"model": self.model})


def run_explain(
    service: AiService, result: EngineResult, rules: RiskRules, *, pipeline: str = "v1"
) -> explain_prompt.ExplainLlm:
    """The model's raw explanation (v2: allowed ids listed, per-result contract)."""
    if pipeline == "v2":
        task = _with_output(EXPLAIN, explain_prompt.contract_for(result))
        raw: explain_prompt.ExplainLlm = run_messages(
            service, task, explain_prompt.build_messages_v2(result, rules)
        )
        return raw
    return run_messages(service, EXPLAIN, explain_prompt.build_messages(result, rules))


class ModelExplainer:
    """`risk.explain` with the local model; the rule templates answer when it cannot, or when
    nothing the model wrote is grounded in the result."""

    def __init__(
        self,
        service: AiService,
        fallback: Explainer | None = None,
        *,
        pipeline: str | None = None,
    ) -> None:
        self.service = service
        self.fallback = fallback or TemplateExplainer()
        self.pipeline = pipeline or EXPLAIN_PIPELINE

    @property
    def model(self) -> str:
        return self.service.model_for(EXPLAIN)

    def explain(self, result: EngineResult, rules: RiskRules) -> ExplainOutput:
        try:
            raw = run_explain(self.service, result, rules, pipeline=self.pipeline)
        except AiError as exc:
            out = self.fallback.explain(result, rules)
            return out.model_copy(update={"fallback_reason": exc.code})
        parsed = explain_prompt.parse(
            raw, result, rules, fallback_summary=template_summary(result, rules)
        )
        if not parsed.points:
            out = self.fallback.explain(result, rules)
            return out.model_copy(
                update={"fallback_reason": "ai_ungrounded", "dropped": parsed.dropped}
            )
        return parsed.model_copy(update={"model": self.model})


def fact_extractor(service: AiService | None = None) -> FactExtractor:
    """The model-backed extractor when an AI provider is configured, else the heuristic."""
    if service is not None and ai_connected(service):
        return ModelFactExtractor(service)
    return HeuristicFactExtractor()


def explainer(service: AiService | None = None) -> Explainer:
    if service is not None and ai_connected(service):
        return ModelExplainer(service)
    return TemplateExplainer()
