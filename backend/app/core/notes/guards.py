"""Code guards on drafted note text: what a model may and may not say.

A sentence is dropped when it
* states a number that is not in the facts (`unsupported_number`);
* names a table, column, field or quoted object that is not in the facts (`unsupported_name`);
* draws a legal conclusion ("compliant", "lawful", "مشروعة", ...) (`legal_conclusion`);
* contains something that looks like a data value: an e-mail address, a masked value shape
  (`Aaaa`, `9999`, `عععع`) or a long digit string (`sample_value`);
* is written in the wrong language for its half of the bilingual note (`wrong_language`).

Pure functions; `check_sentence` returns the reason a sentence is rejected, or None.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.core.notes.facts import NUMBER, normalize_number

SENTENCE_END = re.compile(r"(?<=[.!?؟؛])\s+|\n+")

# Legal conclusions. English with word boundaries; Arabic stems match inside words because
# Arabic attaches prefixes (و، ب، ال) to them.
_LEGAL_EN = re.compile(
    # "compliance" is a conclusion ("in compliance with"), except as the name of an activity
    # ("compliance checks", "the compliance team").
    r"\b(?:non-?compliant|compliant|non-?compliance|"
    r"compliance(?!\s+(?:checks?|reviews?|audits?|teams?|officers?|function|programmes?))|"
    r"lawful(?:ly)?|unlawful(?:ly)?|"
    r"illegal(?:ly)?|legally|violat(?:e|es|ed|ing|ion|ions)|"
    r"meets? (?:the |all )?(?:legal |regulatory |pdpl )?requirements|"
    r"(?:permitted|allowed|prohibited|required) (?:by|under) (?:the )?(?:law|pdpl|regulation)|"
    r"in (?:line|accordance) with (?:the )?(?:law|pdpl|regulation)|conforms? to|certified)\b",
    re.IGNORECASE,
)
_LEGAL_AR = re.compile(
    r"متوافق|ممتثل|امتثال|نظامي(?!ن(?:\W|$))|قانوني|مشروعي?ة|غير مشروع|مخالف|يخالف|ينتهك|انتهاك|"
    r"يستوفي المتطلبات|تستوفي المتطلبات"
)
# "Legal basis" is a fair open question ("What is the legal basis?") but not a statement.
_LEGAL_BASIS = re.compile(r"\blegal basis\b|الأساس النظامي|الأساس القانوني|السند النظامي", re.I)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_MASK_SHAPE = re.compile(r"(?<!\w)(?:[A][a]{3,}|[a]{4,}|[9٩]{4,}|ع{3,}|\*{4,})(?!\w)")

# Quoted spans and identifier-like tokens must be names from the facts.
_QUOTED = re.compile(r"[\"“”«»`]([^\"“”«»`\n]{1,80})[\"“”«»`]")
_IDENTIFIER = re.compile(r"(?<![\w.])[A-Za-z][A-Za-z0-9]*(?:[_.][A-Za-z0-9]+)+(?![\w])")
_NAMED_BEFORE = re.compile(r"\b([A-Za-z][\w.]*)\s+(?:tables?|columns?|fields?)\b", re.IGNORECASE)
_NAMED_AFTER_AR = re.compile(
    r"(?:جدول|الجدول|جداول|عمود|العمود|أعمدة|حقل|الحقل)\s+([A-Za-z][\w.]*)"
)
_ABBREVIATIONS = frozenset({"e.g", "i.e", "etc", "vs"})
# Words that may stand before "table"/"column" without being a name.
_NOT_NAMES = frozenset(
    """a an the this that these those its their each every any all some no other others same
    related linked main lookup join parent child target source referenced underlying database
    data one two three four several many few more most which whose whole entire new personal
    sensitive identifier key primary foreign sql system systems
    and or of in on to for with by from as is are was were be been has have had its such
    reference audit staging log logs history identifying pending listed remaining affected
    flagged reviewed unreviewed classified""".split()  # noqa: SIM905
)


@dataclass
class GuardReport:
    """Counts of what the guards removed (reasons only: never the dropped text)."""

    checked: int = 0
    dropped: dict[str, int] = field(default_factory=dict)

    def drop(self, reason: str) -> None:
        self.dropped[reason] = self.dropped.get(reason, 0) + 1

    @property
    def dropped_total(self) -> int:
        return sum(self.dropped.values())

    def merge(self, other: GuardReport) -> None:
        self.checked += other.checked
        for reason, count in other.dropped.items():
            self.dropped[reason] = self.dropped.get(reason, 0) + count

    def as_dict(self) -> dict[str, object]:
        return {"checked": self.checked, "dropped": dict(sorted(self.dropped.items()))}


class NameIndex:
    """Case-insensitive lookup of the names in the facts. A dotted or spaced name may also be
    named by its tail: "public.customers" as "customers", "Rawabi Retail.support.tickets" as
    "Retail.support.tickets" or "tickets"."""

    def __init__(self, names: Iterable[str]) -> None:
        self._names = {n.casefold() for n in names if n}
        self._sorted = sorted(self._names, key=len, reverse=True)
        self._tails = {
            name[i + 1 :]
            for name in self._names
            for i, ch in enumerate(name)
            if ch in ". " and name[i + 1 :]
        }

    def __contains__(self, value: str) -> bool:
        key = value.strip().strip(".,;:()[]").casefold()
        if not key:
            return True
        if key in self._names or key in self._tails:
            return True
        parts = key.split(".")
        return len(parts) > 1 and all(p in self._names for p in parts if p)

    def matches_phrase(self, phrase: str) -> bool:
        """A quoted phrase is fine when it is a name, or a name contains it, or it contains one."""
        key = phrase.strip().casefold()
        if not key or key in self:
            return True
        return any(key in name or (len(name) >= 4 and name in key) for name in self._names)

    def strip(self, text: str) -> str:
        """`text` with every known name blanked out (names may contain digits)."""
        out = text
        for name in self._sorted:
            if len(name) >= 2:
                out = re.sub(re.escape(name), " ", out, flags=re.IGNORECASE)
        return out


def states_legal_conclusion(text: str) -> bool:
    """True when `text` reads as a legal conclusion (used to keep declared free text that
    happens to say "compliance" out of the template note)."""
    return bool(_LEGAL_EN.search(text) or _LEGAL_AR.search(text))


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_END.split(text) if s and s.strip()]


def _legal_or_value(sentence: str, *, question: bool) -> str | None:
    if _LEGAL_EN.search(sentence) or _LEGAL_AR.search(sentence):
        return "legal_conclusion"
    is_question = question or sentence.rstrip().endswith(("?", "؟"))
    if _LEGAL_BASIS.search(sentence) and not is_question:
        return "legal_conclusion"
    if _EMAIL.search(sentence) or _MASK_SHAPE.search(sentence):
        return "sample_value"
    return None


def _names_supported(sentence: str, names: NameIndex) -> bool:
    if any(not names.matches_phrase(quoted) for quoted in _QUOTED.findall(sentence)):
        return False
    if any(
        t.casefold() not in _ABBREVIATIONS and t not in names for t in _IDENTIFIER.findall(sentence)
    ):
        return False
    if any(
        t.casefold() not in _NOT_NAMES and t not in names for t in _NAMED_BEFORE.findall(sentence)
    ):
        return False
    return all(t in names for t in _NAMED_AFTER_AR.findall(sentence))


def _number_problem(sentence: str, names: NameIndex, numbers: frozenset[str]) -> str | None:
    for number in NUMBER.findall(names.strip(sentence)):
        normalized = normalize_number(number)
        if normalized not in numbers:
            # A long digit string that is not a known count looks like an identifier value.
            return "sample_value" if len(normalized) >= 7 else "unsupported_number"
    return None


def check_sentence(
    sentence: str, names: NameIndex, numbers: frozenset[str], *, question: bool = False
) -> str | None:
    """The reason `sentence` is rejected, or None when it may stay."""
    problem = _legal_or_value(sentence, question=question)
    if problem is None and not _names_supported(sentence, names):
        problem = "unsupported_name"
    return problem or _number_problem(sentence, names, numbers)


_ARABIC_LETTER = re.compile(r"[\u0621-\u064A\u0671-\u06D3]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_ENUMERATOR = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+")


def wrong_language(sentence: str, lang: str, names: NameIndex) -> bool:
    """True when a sentence of the Arabic half is not Arabic (or the reverse). Names from the
    facts are left out of the count: table names are Latin in both halves."""
    text = names.strip(sentence)
    arabic = len(_ARABIC_LETTER.findall(text))
    latin = len(_LATIN_LETTER.findall(text))
    if lang == "ar":
        return latin > arabic
    return arabic > latin


def guard_text(
    text: str,
    names: NameIndex,
    numbers: frozenset[str],
    report: GuardReport,
    *,
    question: bool = False,
    lang: str | None = None,
) -> str:
    """`text` without the sentences the guards reject (the report counts them). With `lang`,
    a sentence in the other language is rejected too."""
    kept: list[str] = []
    for sentence in split_sentences(_ENUMERATOR.sub("", text.strip())):
        report.checked += 1
        reason = check_sentence(sentence, names, numbers, question=question)
        if reason is None and lang is not None and wrong_language(sentence, lang, names):
            reason = "wrong_language"
        if reason is None:
            kept.append(sentence)
        else:
            report.drop(reason)
    return " ".join(kept)
