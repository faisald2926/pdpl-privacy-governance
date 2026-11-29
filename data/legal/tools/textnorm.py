"""Loading official source text and the quote-matching normalisation.

Normalisation is deliberately limited to layout and typography, never wording:
  * whitespace runs (incl. line breaks and non-breaking spaces) collapse to one space;
  * hyphenation at line ends ("word-\\nword") is accepted both with and without the hyphen;
  * curly quotes and apostrophes become straight ones (soft hyphens are dropped).
Nothing else is changed: case, punctuation and spelling must match the source exactly.
"""

from __future__ import annotations

import hashlib
import re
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


def _pages_from_pdf(path: Path) -> list[str] | None:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return None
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
    """Return (text, origin) for a source, honouring `page_range`. origin is 'pdf', 'extract' or 'missing'."""
    pages: list[str] | None = None
    origin = "missing"
    local = source.get("local_file")
    if local:
        pdf = repo_root / local
        if pdf.is_file():
            pages = _pages_from_pdf(pdf)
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


def split_articles(text: str, heading_regex: str) -> dict[int, str]:
    pattern = re.compile(heading_regex, re.M)
    matches = list(pattern.finditer(text))
    articles: dict[int, str] = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        number = int(m.group(1))
        if number in articles:  # duplicate heading inside one source -> keep the first, flag later
            articles[number] += "\n" + text[m.start():end]
        else:
            articles[number] = text[m.start():end]
    return articles


def _find_numbered(block: str, token: str) -> str | None:
    """Slice of `block` from the line starting with paragraph `token` to the next sibling."""
    if token.isdigit():
        start = re.search(rf"(?m)^[ \t]*{token}[ \t]*[-.)]", block)
        if not start:
            return None
        nxt = re.search(rf"(?m)^[ \t]*{int(token) + 1}[ \t]*[-.)]", block[start.end():])
        return block[start.start(): start.end() + nxt.start()] if nxt else block[start.start():]
    letter = re.escape(token)
    start = re.search(rf"(?mi)^[ \t]*{letter}[ \t]*[).]", block)
    if not start:
        return None
    nxt_letter = chr(ord(token.lower()) + 1)
    nxt = re.search(rf"(?mi)^[ \t]*{nxt_letter}[ \t]*[).]", block[start.end():])
    return block[start.start(): start.end() + nxt.start()] if nxt else block[start.start():]


def locate(text: str, heading_regex: str, number: int, subs: list[str]) -> str | None:
    """Return the text of article `number` (and nested paragraph `subs`), or None if absent."""
    articles = split_articles(text, heading_regex)
    block = articles.get(number)
    if block is None:
        return None
    for token in subs:
        block = _find_numbered(block, token)
        if block is None:
            return None
    return block


def parse_subs(subs: str) -> list[str]:
    return re.findall(r"\(([0-9A-Za-z]+)\)", subs or "")
