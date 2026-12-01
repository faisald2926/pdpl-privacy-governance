"""Loading official source text and the quote-matching normalisation.

Normalisation is deliberately limited to layout and typography, never wording:
  * whitespace runs (incl. line breaks and non-breaking spaces) collapse to one space;
  * hyphenation at line ends ("word-\\nword") is accepted both with and without the hyphen;
  * curly quotes and apostrophes become straight ones (soft hyphens are dropped).
Nothing else is changed: case, punctuation and spelling must match the source exactly.

Arabic sources (`language: ar`) are numbered the Arabic way: articles are headed with ordinal
words ("المادة الحادية والعشرون" = Article 21), paragraphs with digits ("1-") and sub-paragraphs
with letters in abjad order (أ ب ج د هـ و ز ح ط ي ...), which the citations write as (a)(b)(c)...
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

CURLY = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"',
})

_LINE_END_HYPHEN = re.compile(r"(\w)-[ \t]*\r?\n\s*(\w)")
_WS = re.compile(r"\s+")
_PAGE_MARKER = re.compile(r"(?m)^=== page (\d+) ===[ \t]*$")


def _base(text: str) -> str:
    return text.replace("­", "").translate(CURLY)


def normalize(text: str, keep_line_end_hyphen: bool = True) -> str:
    text = _base(text)
    text = _LINE_END_HYPHEN.sub(r"\1-\2" if keep_line_end_hyphen else r"\1\2", text)
    return _WS.sub(" ", text).strip()


def normalized_variants(text: str) -> tuple[str, str]:
    """(hyphen kept, hyphen removed) variants of a source text."""
    return normalize(text, True), normalize(text, False)


def quote_in_text(quote: str, text: str) -> bool:
    q = normalize(quote, True)
    return any(q in variant for variant in normalized_variants(text))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    """SHA-256 of a text extract after Unicode NFC and whitespace normalisation (line breaks and
    indentation do not count, every character of the wording does). Used for official texts
    published as web pages (`format: html`), where the file itself is not the official artefact."""
    normalized = _WS.sub(" ", unicodedata.normalize("NFC", text)).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _pages_from_pdf(path: Path, text_layer: str | None = None) -> list[str] | None:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return None
    if text_layer == "visual_rtl":  # text stored in drawing order: rebuild reading order from glyph positions
        import pdf_ar_extract

        return pdf_ar_extract.pages(path)
    with fitz.open(path) as doc:
        return [page.get_text() for page in doc]


def _pages_from_extract(path: Path) -> list[str]:
    raw = path.read_text(encoding="utf-8")
    parts = _PAGE_MARKER.split(raw)
    pages: dict[int, str] = {}
    for i in range(1, len(parts) - 1, 2):
        pages[int(parts[i])] = parts[i + 1]
    if not pages:
        return [raw]
    return [pages.get(n, "") for n in range(1, max(pages) + 1)]


def load_source_text(source: dict, repo_root: Path) -> tuple[str | None, str]:
    """Return (text, origin) for a source, honouring `page_range`. origin is 'pdf', 'extract' or 'missing'.
    A PDF with `text_layer: visual_rtl` is read with pdf_ar_extract (which raises ExtractError on
    anything it does not recognise)."""
    pages: list[str] | None = None
    origin = "missing"
    local = source.get("local_file")
    if local:
        pdf = repo_root / local
        if pdf.is_file():
            pages = _pages_from_pdf(pdf, source.get("text_layer"))
            if pages is not None:
                origin = "pdf"
    if pages is None and source.get("text_extract"):
        extract = repo_root / source["text_extract"]
        if extract.is_file():
            pages = _pages_from_extract(extract)
            origin = "extract"
    if pages is None:
        return None, "missing"
    page_range = source.get("page_range")
    if page_range:
        first, last = page_range
        pages = pages[first - 1:last]
    return "\n".join(pages), origin


# --------------------------------------------------------------------------- article references

ARTICLE_REF = re.compile(r"^(?P<prefix>PDPL|IR|TR-2023) Art\. (?P<num>\d+)(?P<subs>(?:\([0-9A-Za-z]+\))*)$")
SECTION_REF = re.compile(r"^(?P<prefix>Guide|NDMO-Std):\s+(?P<section>.+)$")
PARAGRAPH_SIGN_REF = re.compile(r"^§\s+(?P<section>.+)$")


# Arabic numbering --------------------------------------------------------------------------------

_AR_MARKS = re.compile("[ً-ْٰـ]")  # harakat, dagger alef, tatweel
_AR_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا"})
_AR_UNITS = {
    "اولى": 1, "اول": 1, "حادية": 1, "حادي": 1, "ثانية": 2, "ثاني": 2, "ثالثة": 3, "ثالث": 3,
    "رابعة": 4, "رابع": 4, "خامسة": 5, "خامس": 5, "سادسة": 6, "سادس": 6, "سابعة": 7, "سابع": 7,
    "ثامنة": 8, "ثامن": 8, "تاسعة": 9, "تاسع": 9, "عاشرة": 10, "عاشر": 10,
}
_AR_TENS = {
    "عشرون": 20, "عشرين": 20, "ثلاثون": 30, "ثلاثين": 30, "اربعون": 40, "اربعين": 40,
    "خمسون": 50, "خمسين": 50, "ستون": 60, "ستين": 60, "سبعون": 70, "سبعين": 70,
    "ثمانون": 80, "ثمانين": 80, "تسعون": 90, "تسعين": 90,
}
_AR_ONE_IN_COMPOUND = {"حادية", "حادي"}  # 11, 21, 31 ... ("الأولى" is 1 only on its own)
_AR_TEEN = {"عشرة", "عشر"}

# Sub-paragraph letters in abjad order: (a) = أ, (b) = ب, (c) = ج, (d) = د, (e) = هـ, (f) = و ...
ABJAD = ("أ", "ب", "ج", "د", "هـ", "و", "ز", "ح", "ط", "ي", "ك", "ل", "م", "ن",
         "س", "ع", "ف", "ص", "ق", "ر", "ش", "ت", "ث", "خ", "ذ", "ض", "ظ", "غ")
_AR_LETTER_RX = {"أ": "[أا]", "هـ": "هـ?"}
_AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def arabic_ordinal(words: str) -> int | None:
    """Article number of an Arabic ordinal heading: 'الأولى' -> 1, 'الحادية عشرة' -> 11,
    'الثالثة والأربعون' -> 43. Feminine and masculine forms, nominative and genitive tens,
    with or without brackets. None when the words are not an ordinal from 1 to 99."""
    text = _AR_MARKS.sub("", unicodedata.normalize("NFC", words)).translate(_AR_ALEF).strip(" ()[]:.")
    tokens = []
    for word in text.split():
        for prefix in ("وال", "ال"):
            if word.startswith(prefix):
                word = word[len(prefix):]
                break
        tokens.append(word)
    if len(tokens) == 1:
        word = tokens[0]
        if word in _AR_TENS:
            return _AR_TENS[word]
        if word in _AR_UNITS and word not in _AR_ONE_IN_COMPOUND:
            return _AR_UNITS[word]
        return None
    if len(tokens) == 2 and tokens[0] in _AR_UNITS:
        unit, second = _AR_UNITS[tokens[0]], tokens[1]
        if unit == 1 and tokens[0] not in _AR_ONE_IN_COMPOUND or unit == 10:
            return None
        if second in _AR_TEEN:
            return 10 + unit
        if second in _AR_TENS:
            return _AR_TENS[second] + unit
    return None


def article_number(label: str) -> int | None:
    """Number in an article heading: digits ('31') or an Arabic ordinal ('الحادية والثلاثون')."""
    label = label.strip()
    if label.isdigit():
        return int(label)
    return arabic_ordinal(label)


def arabic_letter(token: str) -> str:
    """Arabic sub-paragraph letter for a citation letter: 'a' -> 'أ', 'e' -> 'هـ', 'f' -> 'و'."""
    index = ord(token.lower()) - ord("a")
    if not 0 <= index < len(ABJAD):
        raise ValueError(f"no Arabic sub-paragraph letter for ({token})")
    return ABJAD[index]


# Locating articles and paragraphs ---------------------------------------------------------------

def split_articles(text: str, heading_regex: str) -> dict[int, str]:
    pattern = re.compile(heading_regex, re.M)
    # Headings whose label is not a number (e.g. a body line that starts with "المادة") are ignored.
    matches = [(m, n) for m in pattern.finditer(text) if (n := article_number(m.group(1))) is not None]
    articles: dict[int, str] = {}
    for i, (m, number) in enumerate(matches):
        end = matches[i + 1][0].start() if i + 1 < len(matches) else len(text)
        if number in articles:  # duplicate heading inside one source -> keep the first, flag later
            articles[number] += "\n" + text[m.start():end]
        else:
            articles[number] = text[m.start():end]
    return articles


def _slice(block: str, start_rx: str, next_rx: str | None, flags: str) -> str | None:
    start = re.search(rf"(?m{flags})^[ \t]*{start_rx}", block)
    if not start:
        return None
    nxt = re.search(rf"(?m{flags})^[ \t]*{next_rx}", block[start.end():]) if next_rx else None
    return block[start.start(): start.end() + nxt.start()] if nxt else block[start.start():]


def _find_numbered(block: str, token: str, arabic: bool = False) -> str | None:
    """Slice of `block` from the line starting with paragraph `token` to the next sibling.
    English: '1-' / '1.' / '1)' and 'a)' / 'A.'; Arabic: '1-' (or '١-') and 'أ-' (abjad order)."""
    if token.isdigit():
        if arabic:
            def digits(n: int) -> str:
                return f"(?:{n}|{str(n).translate(_AR_DIGITS)})[ \t]*[-–.)]"
        else:
            def digits(n: int) -> str:
                return f"{n}[ \t]*[-.)]"
        return _slice(block, digits(int(token)), digits(int(token) + 1), "")
    if arabic:
        index = ABJAD.index(arabic_letter(token))

        def letter(i: int) -> str:
            return f"{_AR_LETTER_RX.get(ABJAD[i], ABJAD[i])}[ \t]*[-–.)]"

        return _slice(block, letter(index), letter(index + 1) if index + 1 < len(ABJAD) else None, "")
    nxt_letter = chr(ord(token.lower()) + 1)
    return _slice(block, f"{re.escape(token)}[ \t]*[).]", f"{nxt_letter}[ \t]*[).]", "i")


def locate(text: str, heading_regex: str, number: int, subs: list[str], arabic: bool = False) -> str | None:
    """Return the text of article `number` (and nested paragraph `subs`), or None if absent.
    `arabic`: the source is numbered the Arabic way (ordinal headings, abjad sub-paragraph letters)."""
    articles = split_articles(text, heading_regex)
    block = articles.get(number)
    if block is None:
        return None
    for token in subs:
        block = _find_numbered(block, token, arabic)
        if block is None:
            return None
    return block


def paragraph_numbers(block: str) -> list[int]:
    """Top-level paragraph numbers of an article block ('1-', '2.', '١-' ...): the run 1, 2, 3 ...
    of lines that start with the next number (a wrapped line starting '5) and (6) of ...' is not one)."""
    numbers: list[int] = []
    for found in re.findall(r"(?m)^[ \t]*([0-9]{1,2}|[٠-٩]{1,2})[ \t]*[-–.)]", block):
        n = int(found.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
        if n == len(numbers) + 1:
            numbers.append(n)
    return numbers


def parse_subs(subs: str) -> list[str]:
    return re.findall(r"\(([0-9A-Za-z]+)\)", subs or "")
