"""Checks on every final answer: legal-conclusion guard, identifier masking, citation choice."""

from __future__ import annotations

import re

from app.modules.assistant.citations import Citation, dedupe
from app.modules.assistant.masking import mask_text
from app.modules.assistant.text import fold_ar

# A legal conclusion, not a fact name ("legal basis" / "الأساس النظامي" are fine).
_LEGAL_EN = re.compile(
    r"\b(?:non[- ]?compliant|compliant|compliance with|complies|comply with|lawful|unlawful|"
    r"illegal|in breach of|breach(?:es)? (?:the )?(?:pdpl|law)|violat(?:es|ion of|ing) "
    r"(?:the )?(?:pdpl|law|regulation)|meets (?:the )?(?:pdpl|law|legal requirements)|"
    r"is (?:not )?legal|(?:not )?legally (?:obliged|obligated|required|allowed|permitted)|"
    r"can(?:not)? legally|(?:are|is) (?:not )?(?:obliged|obligated) (?:by law )?to)\b",
    re.IGNORECASE,
)
_LEGAL_AR = re.compile(
    r"(?:ممتثل|يمتثل|تمتثل|متوافق(?:ه)? مع (?:ال)?نظام|يتوافق مع (?:ال)?نظام|"
    r"غير نظامي|غير قانوني|قانونيه المعالجه|مخالف(?:ه)? (?:لل|ل)?نظام|مشروعه المعالجه|"
    r"معالجه مشروعه|معالجه نظاميه)"
)

DEFERRAL = {
    "en": (
        "_Note: this describes the recorded facts only. Whether the processing meets the PDPL "
        "is for the privacy officer to decide._"
    ),
    "ar": (
        "_ملاحظة: هذا وصف للحقائق المسجلة فقط، أما الحكم على مدى استيفاء المعالجة لمتطلبات "
        "النظام فيعود إلى مسؤول الخصوصية._"
    ),
}

MAX_CITATIONS = 8


# A question that asks for a verdict ("is X compliant?", "هل … نظامية؟").
_ASKS_EN = re.compile(
    r"\b(?:compliant|compliance|comply|complies|lawful|unlawful|is it legal|allowed under|"
    r"permitted under|violate[sd]?|breach(?:es)?|legally|obliged to|obligated to|"
    r"required by law|does the (?:pdpl|law) (?:require|allow|permit))\b|\blegal\s*\?",
    re.IGNORECASE,
)
# "مسموح" (allowed) alone is not a verdict ("من المسموح له برؤية النتائج؟" asks who may see
# results): it counts in a yes/no question or next to a legal word.
_ASKS_AR = re.compile(
    r"(?:ممتثل|امتثال|متوافق|يتوافق|مخالف|يجوز|ملزم|يلزمنا|يلزم النظام|قانونا|نظاما|"
    r"(?:^|\s)هل\s.*(?:نظامي|قانوني|مشروع|مسموح)|"
    r"مسموح\s.*(?:نظام|قانون|حمايه البيانات))"
)


def asks_legal(question: str) -> bool:
    return bool(_ASKS_EN.search(question) or _ASKS_AR.search(fold_ar(question)))


def has_legal_conclusion(text: str) -> bool:
    return bool(_LEGAL_EN.search(text) or _LEGAL_AR.search(fold_ar(text)))


_SENTENCE = re.compile(r"(?<=[.!?؟])\s+")


def strip_legal_conclusions(text: str) -> tuple[str, bool]:
    """For a question that asks for a verdict: the answer without the sentences that state one
    (the deferral note is added afterwards). Returns the text and whether anything was cut."""
    cut = False
    paragraphs: list[str] = []
    for line in text.split("\n"):
        sentences = _SENTENCE.split(line)
        kept = [s for s in sentences if not (s.strip() and has_legal_conclusion(s))]
        if len(kept) < len(sentences):
            cut = True
            if not any(s.strip() for s in kept):
                continue
        paragraphs.append(" ".join(kept))
    return ("\n".join(paragraphs).strip(), True) if cut else (text, False)


def apply_guards(text: str, lang: str) -> tuple[str, list[str]]:
    """The answer with identifiers masked and a deferral note when it sounds like a verdict."""
    flags: list[str] = []
    masked = mask_text(text)
    # The model only ever sees tags; a value-shaped string in its answer is masked again.
    if masked.masked:
        flags.append("answer_masked")
        text = masked.text
    if has_legal_conclusion(text):
        flags.append("legal_guard")
        note = DEFERRAL["ar" if lang == "ar" else "en"]
        if note not in text:
            text = f"{text.rstrip()}\n\n{note}"
    return text, flags


def _mention_position(answer: str, citation: Citation) -> int:
    folded = fold_ar(answer).lower()
    label = fold_ar(citation.label).lower()
    candidates = [label]
    if "." in label:
        candidates.append(label.rsplit(".", 1)[-1])  # table name without schema
    best = -1
    for candidate in candidates:
        if len(candidate) < 3:
            continue
        position = folded.find(candidate)
        if position >= 0 and (best < 0 or position < best):
            best = position
    return best


def choose_citations(answer: str, collected: list[Citation]) -> list[Citation]:
    """Citations the answer mentions (in reading order), else the first ones the tools gave."""
    unique = dedupe(collected)
    mentioned = [(c, _mention_position(answer, c)) for c in unique]
    hits = [(c, p) for c, p in mentioned if p >= 0]
    if hits:
        hits.sort(key=lambda pair: pair[1])
        chosen = [c for c, _ in hits]
        # Keep the record-level links (paths, assessments, help topics) that back the answer.
        for citation in unique:
            if (
                citation.kind
                in (
                    "join_path",
                    "linkability",
                    "help",
                    "review_queue",
                    "map",
                    "connection",
                    "actions",
                )
                and citation not in chosen
            ):
                chosen.insert(0, citation)
        return dedupe(chosen)[:MAX_CITATIONS]
    return unique[: min(6, MAX_CITATIONS)]
