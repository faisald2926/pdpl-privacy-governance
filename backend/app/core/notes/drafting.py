"""`notes.draft`: a bilingual note drafted from an object's facts, by a local model or a template.

The model (platform setting for the task; default `qwen3:8b`, alternative `iKhalid/ALLaM:7b`)
sees only the fact sheet from the explore capabilities (`facts.py`) and answers one JSON object
whose schema Ollama enforces through `format`, at temperature 0. The guards (`guards.py`) then
drop every sentence with an unsupported number or name, a legal conclusion or a value-like
string. The deterministic template note answers instead when AI is off or unreachable, the
answer is invalid, or the guards leave too little; the result says why (`fallback_reason`).

Either way the result is a suggestion: the note is stored as `ai_note` with basis
`ai_suggested` and shown as "AI suggestion · <model>" (or "template draft") until a person
confirms or edits it.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.core.ai.providers import AiError, AiInvalidOutputError
from app.core.ai.service import AiService
from app.core.ai.tasks import AiTask, ai_tasks
from app.core.i18n import l10n
from app.core.notes import templates
from app.core.notes.facts import DraftFacts
from app.core.notes.guards import GuardReport, NameIndex, guard_text

# qwen3:8b by default: on the 42 Rawabi objects it never fell back to the template (ALLaM 7B did in
# 33%, writing English in the Arabic half) and scored better on accuracy and usefulness
# (docs/evaluation-ai-tasks.md). It is also the assistant's model, so one model stays resident on
# an 8 GB GPU. ALLaM stays selectable in the platform settings.
DEFAULT_MODEL = "qwen3:8b"
ALTERNATIVE_MODEL = "iKhalid/ALLaM:7b"
PROMPT_VERSION = "notes.draft/1"
MAX_POINTS = 4
MAX_QUESTIONS = 3
# Fall back to the template when the guards drop more than this share of the sentences.
MAX_DROPPED_SHARE = 0.5

Sentence = Annotated[str, StringConstraints(max_length=400)]


def _inline_schema(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return _inline_schema(defs[ref.removeprefix("#/$defs/")], defs)
        return {k: _inline_schema(v, defs) for k, v in node.items() if k not in {"title"}}
    if isinstance(node, list):
        return [_inline_schema(item, defs) for item in node]
    return node


class DraftLlm(BaseModel):
    """What the model answers (its JSON schema is Ollama's `format`)."""

    about_ar: Sentence = Field(description="ما يحتويه هذا العنصر أو ما يفعله، بكلمات بسيطة")
    about_en: Sentence = Field(description="What this object holds or does, in plain words")
    privacy_points_ar: list[Sentence] = Field(max_length=MAX_POINTS)
    privacy_points_en: list[Sentence] = Field(max_length=MAX_POINTS)
    open_questions_ar: list[Sentence] = Field(max_length=MAX_QUESTIONS)
    open_questions_en: list[Sentence] = Field(max_length=MAX_QUESTIONS)

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        schema = super().model_json_schema(*args, **kwargs)
        defs = dict(schema.pop("$defs", {}))
        out = _inline_schema(schema, defs)
        assert isinstance(out, dict)  # noqa: S101 - an object schema stays an object
        return out


NOTES_DRAFT = ai_tasks.register(
    AiTask(
        key="notes.draft",
        module="notes",
        name=l10n(
            "Draft a note on a table, domain or activity", "صياغة ملاحظة عن جدول أو نطاق أو نشاط"
        ),
        default_model=DEFAULT_MODEL,
        output=DraftLlm,
        core=True,
    )
)

SYSTEM = """You draft a short review note for a privacy team about one object of a company's \
data catalog or risk register. Write plain Modern Standard Arabic and plain English; the Arabic \
says the same as the English. Answer with one JSON object.

Rules:
1. Use only the facts given. Do not invent tables, columns, systems, activities, numbers, \
people, laws or examples.
2. Copy names of tables, columns and systems exactly as written in the facts. Use a number only \
if it appears in the facts; never calculate new numbers or percentages.
3. Never give a legal conclusion: do not say the object is compliant, lawful, legal, a \
violation or meets requirements. Point out what deserves attention instead.
4. Never write example data values (names, e-mails, phone numbers, IDs).
5. about: one to three sentences on what the object holds or does.
6. privacy_points: up to 4 short points worth a privacy reviewer's attention (sensitive or \
identifying data, joins to other tables, open reviews, missing safeguards).
7. open_questions: up to 3 short questions for the owner (purpose, access, retention, \
missing facts)."""


# Free text in the facts (descriptions, purposes, owners) is written by people and could hold an
# identifier someone pasted in: it is masked before the model sees it, like every other prompt.
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_FREE_TEXT_MASKS = (
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[EMAIL]"),
    (re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]){11,30}\b"), "[IBAN]"),
    (re.compile(r"(?<![\w+])(?:(?:\+|00)\s?966[\s-]?|0)?5\d(?:[\s-]?\d){7}(?![\d])"), "[PHONE]"),
    (re.compile(r"(?<![\w-])\d{9,}(?![\w-])"), "[NUMBER]"),
)


def mask_free_text(text: str) -> str:
    """E-mails, IBANs, mobile numbers and digit runs of 9+ become tags (Arabic-Indic digits too)."""
    out = text.translate(_ARABIC_DIGITS)
    for pattern, tag in _FREE_TEXT_MASKS:
        out = pattern.sub(tag, out)
    return out


def build_prompt(facts: DraftFacts) -> str:
    return f"Facts:\n{mask_free_text(facts.sheet)}\n\nReturn the JSON object."


@dataclass(frozen=True)
class DraftSections:
    about: str
    points: list[str]
    questions: list[str]


@dataclass
class DraftResult:
    """A drafted note body and how it was made (metadata only, no facts or prompt text)."""

    body: str
    generator: Literal["model", "template"]
    model: str | None
    fallback_reason: str | None
    guard: GuardReport = field(default_factory=GuardReport)
    latency_ms: int = 0

    def meta(self) -> dict[str, Any]:
        return {
            "prompt_version": PROMPT_VERSION,
            "fallback_reason": self.fallback_reason,
            "guard": self.guard.as_dict(),
            "latency_ms": self.latency_ms,
        }


def _guard_sections(
    out: DraftLlm, facts: DraftFacts, report: GuardReport
) -> dict[str, DraftSections]:
    names = NameIndex(facts.names)
    numbers = facts.numbers
    sections: dict[str, DraftSections] = {}
    for lang in ("ar", "en"):
        about = guard_text(getattr(out, f"about_{lang}"), names, numbers, report, lang=lang)
        points = [
            kept
            for item in getattr(out, f"privacy_points_{lang}")[:MAX_POINTS]
            if (kept := guard_text(item, names, numbers, report, lang=lang))
        ]
        questions = [
            kept
            for item in getattr(out, f"open_questions_{lang}")[:MAX_QUESTIONS]
            if (kept := guard_text(item, names, numbers, report, question=True, lang=lang))
        ]
        sections[lang] = DraftSections(about, points, questions)
    return sections


def render_body(facts_key: str, sections: dict[str, DraftSections]) -> str:
    """Light markdown: the Arabic part, a rule, then the English part."""
    parts: list[str] = []
    for lang in ("ar", "en"):
        section = sections[lang]
        heads = templates.headings(facts_key, lang)
        block = [f"**{heads['about']}**", section.about]
        if section.points:
            block += ["", f"**{heads['points']}**", *(f"- {p}" for p in section.points)]
        if section.questions:
            block += ["", f"**{heads['questions']}**", *(f"- {q}" for q in section.questions)]
        parts.append("\n".join(block))
    return "\n\n---\n\n".join(parts)


def template_result(facts: DraftFacts, reason: str, *, latency_ms: int = 0) -> DraftResult:
    sections = {lang: DraftSections(**templates.sections(facts, lang)) for lang in ("ar", "en")}
    return DraftResult(
        body=render_body(facts.facts_key, sections),
        generator="template",
        model=None,
        fallback_reason=reason,
        latency_ms=latency_ms,
    )


def draft_note(facts: DraftFacts, ai: AiService | None) -> DraftResult:
    """Draft with the model when AI is on; otherwise (or on any failure) with the template."""
    if ai is None or ai.provider.name == "none":
        return template_result(facts, "ai_disabled")
    model = ai.model_for(NOTES_DRAFT)
    started = time.monotonic()
    try:
        out = ai.run(NOTES_DRAFT, build_prompt(facts), system=SYSTEM)
    except AiInvalidOutputError:
        return template_result(facts, "ai_invalid_output", latency_ms=_ms(started))
    except AiError as exc:
        return template_result(facts, exc.code, latency_ms=_ms(started))
    latency = _ms(started)
    report = GuardReport()
    sections = _guard_sections(out, facts, report)
    too_thin = not sections["ar"].about or not sections["en"].about
    too_many_dropped = report.checked and report.dropped_total / report.checked > MAX_DROPPED_SHARE
    if too_thin or too_many_dropped or report.checked == 0:
        result = template_result(facts, "guard_rejected", latency_ms=latency)
        result.guard = report
        result.model = model  # the model that was tried (the body is the template's)
        return result
    return DraftResult(
        body=render_body(facts.facts_key, sections),
        generator="model",
        model=model,
        fallback_reason=None,
        guard=report,
        latency_ms=latency,
    )


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)
