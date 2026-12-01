#!/usr/bin/env python3
"""Text of an official Arabic PDF whose text layer is stored in visual (right-to-left) order.

Some official Arabic PDFs (the SDAIA edition of the PDPL Implementing Regulation) store their text
the way it is drawn, not the way it is read: words of a line come out reversed or split
(`التعريفات :الأولى المادة` for «المادة الأولى: التعريفات»), letters are presentation forms,
brackets are mirrored (`)3(`), numbers are reversed when read right to left, and the layer holds
invisible filler glyphs ("!"). PyMuPDF's plain `get_text()` keeps the stream order, so this module
rebuilds each line from the glyph positions instead:

  1. glyphs are grouped into visual lines by baseline, and read right to left (x descending);
     a combining mark (haraka) stays with the letter it follows in the stream;
  2. digit and Latin runs, which are drawn left to right, are turned back; brackets are mirrored back;
     Unicode NFKC turns presentation forms into letters (ﻟ -> ل, ﻻ -> لا);
  3. narrow "!" glyphs (under 0.375 em) are invisible filler and dropped; a full-width "!", '"' ...
     glyph at the start of a line followed by "-" is a paragraph digit with a broken font mapping
     ('!' = 1, '"' = 2 ...) and is read as that digit; anywhere else it stops the tool;
  4. the running footer (bottom band: page number glyphs and the classification label «عام») is dropped.

Anything unexpected stops the tool (ExtractError): an unknown character, a mis-mapped glyph outside
a paragraph number, a footer with other text, articles not numbered 1..N, or paragraphs and
sub-paragraphs (أ ب ج د هـ و ... in abjad order) out of sequence.

`textnorm.load_source_text` reads sources with `text_layer: visual_rtl` through `pages()`; the
command below also writes the same text, page by page, as the local extract (a legal text: keep it
under private/, never commit it) and prints the PDF's SHA-256 for `sources.json`.

Usage:  python data/legal/tools/pdf_ar_extract.py ir-ar
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import textnorm  # noqa: E402

REPO = TOOLS.parent.parent.parent
FILLER = "!"
FILLER_MAX_EM = 0.375  # glyph width / font size below which "!" is an invisible filler glyph
MISMAPPED_DIGITS = {"!": "1", '"': "2", "#": "3", "$": "4", "%": "5", "&": "6", "'": "7"}
FOOTER_BAND = 50.0  # points above the bottom edge
FOOTER_LABELS = {"", "عام"}  # page-number glyphs are removed first; «عام» = classification "public"
SAME_LINE = 2.0  # baseline tolerance (points)
_SENTINEL = {d: chr(0xE000 + int(d)) for d in MISMAPPED_DIGITS.values()}  # private use, never in text
_LTR_RUN = re.compile(r"[0-9A-Za-z]+")
_MIRROR = str.maketrans("()[]{}", ")(][}{")
_ALLOWED = re.compile(r"[؀-ۿ0-9A-Za-z \n.,:;()\[\]\-–—/«»\"'%*]")


class ExtractError(ValueError):
    """The PDF holds something this reader does not recognise; nothing is guessed."""


@dataclass(frozen=True)
class Glyph:
    x: float  # left edge
    y: float  # baseline
    text: str
    em: float  # width / font size


def visual_lines(glyphs: list[Glyph], page_height: float) -> tuple[list[str], list[str]]:
    """(body lines in reading order, footer lines) of one page; glyphs are in stream order."""
    clusters: list[tuple[float, float, str]] = []
    for g in glyphs:
        if g.text == FILLER and g.em < FILLER_MAX_EM:
            continue
        text = g.text
        if text in MISMAPPED_DIGITS:
            text = _SENTINEL[MISMAPPED_DIGITS[text]]
        if unicodedata.category(text[0]) == "Mn" and clusters and abs(clusters[-1][0] - g.y) < SAME_LINE:
            y, x, prev = clusters[-1]
            clusters[-1] = (y, x, prev + text)
            continue
        clusters.append((g.y, g.x, text))
    rows: dict[float, list[tuple[float, str]]] = {}
    for y, x, text in clusters:
        key = next((k for k in rows if abs(k - y) < SAME_LINE), y)
        rows.setdefault(key, []).append((x, text))
    body: list[str] = []
    footer: list[str] = []
    for y in sorted(rows):
        line = "".join(t for _, t in sorted(rows[y], key=lambda p: -p[0]))
        line = _LTR_RUN.sub(lambda m: m.group(0)[::-1], line).translate(_MIRROR)
        line = unicodedata.normalize("NFKC", line)
        line = re.sub(r"\s+(?=[ً-ْ])", "", line)  # a haraka never starts a word
        line = re.sub(r"\s+", " ", line).strip()
        if y > page_height - FOOTER_BAND:
            footer.append(line)
        elif line:
            body.append(line)
    return [_paragraph_digit(line) for line in body], footer


def _paragraph_digit(line: str) -> str:
    m = re.match(f"^([{''.join(_SENTINEL.values())}]) ?-", line)
    if m:
        digit = next(d for d, s in _SENTINEL.items() if s == m.group(1))
        line = digit + line[1:]
    if any(s in line for s in _SENTINEL.values()):
        raise ExtractError(f"a mis-mapped glyph outside a paragraph number: {line[:60]!r}")
    return line


def page_text(glyphs: list[Glyph], page_height: float, page_no: int) -> str:
    body, footer = visual_lines(glyphs, page_height)
    for line in footer:
        label = re.sub(r"[!\"#$%&'()*+,\s-]", "", line)
        if label not in FOOTER_LABELS:
            raise ExtractError(f"page {page_no}: unexpected footer text {line!r}")
    text = "\n".join(body)
    odd = sorted({ch for ch in text if not _ALLOWED.match(ch)})
    if odd:
        raise ExtractError(f"page {page_no}: unrecognised characters {[f'U+{ord(c):04X}' for c in odd]}")
    return text


def _glyphs(page: object) -> list[Glyph]:
    out = []
    for block in page.get_text("rawdict")["blocks"]:  # type: ignore[attr-defined]
        for line in block.get("lines", []):
            for span in line["spans"]:
                size = span["size"] or 1.0
                for c in span["chars"]:
                    x0, _, x1, _ = c["bbox"]
                    out.append(Glyph(x0, c["origin"][1], c["c"], (x1 - x0) / size))
    return out


def pages(pdf: Path) -> list[str]:
    """Logical-order text of every page of the PDF (footers removed)."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        return [page_text(_glyphs(page), page.rect.height, i + 1) for i, page in enumerate(doc)]


_LETTER = "|".join(re.escape(x) for x in sorted({*textnorm.ABJAD, "ه"}, key=len, reverse=True))


def check_structure(text: str, heading_regex: str) -> list[str]:
    """Articles numbered 1..N in order; in each, paragraphs 1, 2, 3 ... and, under a paragraph,
    sub-paragraphs أ ب ج ... in abjad order. Returns one outline line per article, or raises."""
    headings = [(m, textnorm.article_number(m.group(1))) for m in re.finditer(heading_regex, text, re.M)]
    numbers = [n for _, n in headings if n is not None]
    if not numbers or numbers != list(range(1, len(numbers) + 1)):
        raise ExtractError(f"article headings are not numbered 1..N in order: {numbers}")
    outline = []
    articles = textnorm.split_articles(text, heading_regex)
    for number in numbers:
        tokens = re.findall(rf"(?m)^(\d+|{_LETTER}) ?[-–.)]", articles[number])
        paragraph, letter, shown = 0, 0, []
        for token in tokens:
            if token.isdigit():
                if int(token) != paragraph + 1:
                    raise ExtractError(f"article {number}: paragraph {token} after {paragraph}")
                paragraph, letter = int(token), 0
            else:
                expected = textnorm.ABJAD[letter] if letter < len(textnorm.ABJAD) else None
                if token not in (expected, (expected or "").rstrip("ـ")):
                    raise ExtractError(f"article {number}, paragraph {paragraph}: sub-paragraph "
                                       f"{token} where {expected} was expected")
                letter += 1
            shown.append(token)
        outline.append(f"Art. {number}: {' '.join(shown) or '(no numbered paragraphs)'}")
    return outline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", help="source id in data/legal/sources.json (text_layer: visual_rtl)")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover
        pass
    manifest = json.loads((REPO / "data" / "legal" / "sources.json").read_text(encoding="utf-8"))
    source = next((s for s in manifest["sources"] if s["id"] == args.source), None)
    if source is None or source.get("text_layer") != "visual_rtl" or not source.get("local_file"):
        print(f"ERROR: {args.source} is not a local PDF source with text_layer visual_rtl", file=sys.stderr)
        return 1
    pdf = REPO / source["local_file"]
    try:
        texts = pages(pdf)
        first, last = source.get("page_range") or (1, len(texts))
        outline = check_structure("\n".join(texts[first - 1:last]), source["article_heading_regex"])
    except ExtractError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    out = REPO / source["text_extract"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(f"\n=== page {i} ===\n{t}\n" for i, t in enumerate(texts, 1)), encoding="utf-8",
                   newline="\n")
    print(f"{len(texts)} pages read, pages {first}-{last} used, {len(outline)} articles")
    print("\n".join(f"  {line}" for line in outline))
    print(f"extract written to {source['text_extract']}")
    print(f"sha256 (PDF): {textnorm.sha256_file(pdf)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
