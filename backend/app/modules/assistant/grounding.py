"""The grounding check of an AI answer: every number and named object must come from the lookups.

After the model answers, the answer is compared with the evidence of this turn: the tool results
the model saw (as it saw them: compact, masked JSON), the question and the platform help it
read. Checked:

- **numbers** (counts, scores, percentages, dates, article numbers): each must appear in the
  evidence, as written or as a derivable form (a share 0.4 written as 40%, a list's length);
- **named objects**: `schema.table`, `schema.table.column` and anything written in backticks or
  quotation marks must appear in the evidence;
- **absence claims**: an answer that says something does not exist, while a lookup returned
  close matches, must name at least one of them.

The agent asks the model to rewrite the answer once with the list of problems; what is still not
supported after that is removed sentence by sentence and the answer is flagged. Nothing here
calls a model or sees data values.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.modules.assistant.text import fold_ar

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUMBER = re.compile(r"(?<![\w.\-/])(\d+(?:[.,]\d+)?)(\s?%)?(?![\w\-]|\.\d)")
_IDENT = re.compile(r"(?<![\w.@])([A-Za-z_][\w]+\.[A-Za-z_؀-ۿ][\w؀-ۿ]+(?:\.[\w؀-ۿ]+)?)(?![\w(])")
_TICKS = re.compile(r"`([^`\n]{2,80})`")
_QUOTED = re.compile(r"[“«\"]([^”»\"\n]{3,80})[”»\"]")
_LIST_NUMBER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
_SENTENCE = re.compile(r"(?<=[.!?؟。])\s+|\n+")
_TAG = re.compile(r"\[[A-Z_]+\]")
# A third script in an Arabic or English answer (a model slip: Chinese, Japanese, Korean,
# Cyrillic): never a name from the catalog.
_FOREIGN = re.compile(r"[\u0400-\u04ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+")

# Saying that something is absent (or that someone has none).
_ABSENT = re.compile(
    r"(?:does not exist|doesn't exist|do not exist|no such|not recorded|is not in the catalog|"
    r"there (?:is|are) no\b|(?:does|do)n['’]?t have any|does not have any|has no\b|have no\b|"
    r"owns no\b|no (?:column|table|activity|record)s?\b|none of|not found|"
    r"لا يوجد|لا توجد|غير موجود|ليس هناك|ليست هناك|لا يملك|لا تملك|لا يتضمن|لم يسجل|لم تسجل)",
    re.IGNORECASE,
)
# Small numbers that often appear as words or list structure, and years of the PDPL timeline.
_FREE_NUMBERS = frozenset({"0", "1", "2"})


@dataclass
class Evidence:
    text: str  # folded, lower-cased evidence
    numbers: set[str]
    closest: list[str] = field(default_factory=list)  # names a lookup offered as close matches


@dataclass
class Problems:
    numbers: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    absence: list[str] = field(default_factory=list)  # closest names the answer ignored
    script: list[str] = field(default_factory=list)  # words in a third script (e.g. Chinese)

    @property
    def any(self) -> bool:
        return bool(self.numbers or self.names or self.absence or self.script)

    def items(self) -> list[str]:
        return [*self.numbers, *self.names, *self.script]


def _norm(text: str) -> str:
    return fold_ar(text.translate(_ARABIC_DIGITS)).lower()


def _canonical(number: str) -> str:
    value = number.replace(",", "")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return value or "0"


def _number_forms(value: float) -> set[str]:
    forms = {_canonical(f"{value:.4f}")}
    if 0 <= value <= 1:
        for digits in (0, 1):
            forms.add(_canonical(f"{value * 100:.{digits}f}"))
    return forms


def _collect(node: Any, numbers: set[str], closest: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("closest", "closest_tables_or_domains", "candidates") and isinstance(
                value, list
            ):
                closest.extend(str(v) for v in value)
            _collect(value, numbers, closest)
    elif isinstance(node, list):
        numbers.add(str(len(node)))
        for value in node:
            _collect(value, numbers, closest)
    elif isinstance(node, bool) or node is None:
        return
    elif isinstance(node, int | float):
        numbers.update(_number_forms(float(node)))
    elif isinstance(node, str):
        numbers.update(_numbers_in(node))


def _numbers_in(text: str) -> set[str]:
    out: set[str] = set()
    text = text.translate(_ARABIC_DIGITS)
    for date in _DATE.findall(text):
        out.add(date)
    for match in re.finditer(r"\d+(?:[.,]\d+)?", text):
        raw = match.group(0)
        out.add(_canonical(raw))
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        out.update(_number_forms(value))
    return out


def evidence(tool_outputs: list[str], *extra: str) -> Evidence:
    """Evidence from the tool results the model saw (JSON strings) and extra text."""
    numbers: set[str] = set()
    closest: list[str] = []
    parts: list[str] = []
    for raw in tool_outputs:
        parts.append(raw)
        try:
            _collect(json.loads(raw), numbers, closest)
        except (ValueError, TypeError):
            numbers.update(_numbers_in(raw))
    for text in extra:
        parts.append(text)
        numbers.update(_numbers_in(text))
    return Evidence(text=_norm("\n".join(parts)), numbers=numbers, closest=closest)


def _answer_numbers(answer: str) -> list[str]:
    text = _LIST_NUMBER.sub(" ", answer.translate(_ARABIC_DIGITS))
    text = _TAG.sub(" ", text)
    found: list[str] = []
    for date in _DATE.findall(text):
        found.append(date)
    text = _DATE.sub(" ", text)
    # Identifiers carry digits that are names, not numbers (tmp_import_2019, col_04).
    text = re.sub(r"[\w؀-ۿ]*_[\w؀-ۿ]*", " ", text)
    for match in _NUMBER.finditer(text):
        found.append(_canonical(match.group(1)))
    return found


def _names(answer: str) -> list[str]:
    names: list[str] = []
    for pattern in (_IDENT, _TICKS, _QUOTED):
        for match in pattern.findall(answer):
            name = match.strip().strip(".,:;")
            if name and not _TAG.fullmatch(name):
                names.append(name)
    return list(dict.fromkeys(names))


def _name_supported(name: str, ev: Evidence) -> bool:
    folded = _norm(name)
    if folded in ev.text:
        return True
    # A path written with arrows: every table on it.
    parts = [p for p in re.split(r"\s*(?:→|->|=|,)\s*", folded) if p]
    if len(parts) > 1:
        return all(_name_supported(p, ev) for p in parts)
    # `schema.table.column` (or `table.column`) whose table and column the evidence names
    # separately, e.g. a join written "support.tickets(customer_id)".
    owner, _, last = folded.rpartition(".")
    if owner and last and owner in ev.text:
        return re.search(rf"(?<![\w]){re.escape(last)}(?![\w])", ev.text) is not None
    return False


def check(answer: str, ev: Evidence) -> Problems:
    problems = Problems()
    for number in _answer_numbers(answer):
        if number in _FREE_NUMBERS or number in ev.numbers:
            continue
        if number not in problems.numbers:
            problems.numbers.append(number)
    for name in _names(answer):
        if not _name_supported(name, ev) and name not in problems.names:
            problems.names.append(name)
    for word in _FOREIGN.findall(answer):
        if word not in problems.script:
            problems.script.append(word)
    if ev.closest and _ABSENT.search(fold_ar(answer)):
        folded = _norm(answer)
        mentioned = [c for c in ev.closest if _norm(c) in folded]
        if not mentioned:
            problems.absence = list(dict.fromkeys(ev.closest))[:6]
    return problems


def rewrite_request(problems: Problems, lang: str) -> str:
    """The one message asking the model to fix its answer (in English: the model's working
    language; the answer stays in the user's language)."""
    lines = ["Your answer has statements that the tool results above do not support:"]
    if problems.numbers:
        lines.append("- numbers not in any tool result: " + ", ".join(problems.numbers))
    if problems.names:
        lines.append("- names not in any tool result: " + ", ".join(problems.names))
    if problems.script:
        lines.append(
            "- words in a script that is neither Arabic nor Latin: " + ", ".join(problems.script)
        )
    if problems.absence:
        lines.append(
            "- you say something does not exist, but the lookup returned close matches: "
            + ", ".join(problems.absence)
            + ". Say you could not find an exact match and name these instead."
        )
    language = "Arabic" if lang == "ar" else "English"
    lines.append(
        f"Rewrite the whole answer in {language}, using only facts from the tool results; "
        "remove or correct the statements above. Do not mention this check."
    )
    return "\n".join(lines)


def drop_unsupported(answer: str, problems: Problems) -> tuple[str, int]:
    """Remove the sentences (or list items) that hold an unsupported number or name."""
    items = problems.items()
    if not items:
        return answer, 0
    kept_lines: list[str] = []
    dropped = 0
    for line in answer.split("\n"):
        pieces = [p for p in _SENTENCE.split(line) if p is not None]
        kept = []
        for piece in pieces:
            numbers = set(_answer_numbers(piece))
            names = set(_names(piece))
            foreign = set(_FOREIGN.findall(piece))
            if (
                numbers & set(problems.numbers)
                or names & set(problems.names)
                or foreign & set(problems.script)
            ):
                dropped += 1
                continue
            kept.append(piece)
        if kept or not line.strip():
            kept_lines.append(" ".join(kept) if kept else line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()
    return text, dropped
