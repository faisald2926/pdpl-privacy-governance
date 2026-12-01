#!/usr/bin/env python3
"""Text extract of a law published on the Bureau of Experts portal (laws.boe.gov.sa), as in force.

The BOE page shows every article as originally issued. When a later royal decree amended an
article, the page records the amendment under that article ("تعديلات المادة"). This tool applies
those amendment notes, in page order, to give the text in force: one heading line per article
("المادة الحادية والثلاثون"), then the article's lines, paragraphs as "1- ..." and sub-paragraphs
as "أ- ...". It prints the SHA-256 that `sources.json` records for the extract
(textnorm.sha256_text) and the decrees whose amendments were applied.

Only these amendment forms are recognised; anything else stops the tool (nothing is applied
silently or guessed):
  ألغيت هذه المادة ...                                        the article is repealed
  عدلت هذه المادة ... لتكون بالنص الآتي: "..."                the whole article is replaced
  عدلت الفقرة (N) من هذه المادة ... بالنص الآتي: "N- ..."     paragraph N is replaced
  ... بتعديل التعريفات الآتية ... على النحو الآتي: "N- ..."    definitions (paragraphs) are replaced
  إضافة فقرة (N) إلى هذه المادة ... بالنص الآتي: "N- ..."     paragraph N is added
  إحلال كلمة "X" محل كلمة "Y" الواردة في الفقرة (N)          one word in paragraph N is replaced
  تعديل ديباجة المادة ... بالنص الآتي: "...:...."             the introductory sentence is replaced
  عدلت هذه المادة ... على النحو الآتي: أ- ... ب- ...          several of the above in one note

The page is read from a saved copy (fetch it yourself, e.g. `curl -o page.html <official_url>`);
the extract is a legal text: keep it under private/ (gitignored), never commit it.

Usage:  python data/legal/tools/boe_extract.py PAGE.html OUT.txt
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import textnorm  # noqa: E402


class AmendmentError(ValueError):
    """An amendment note the tool does not recognise, or one that does not fit the article."""


# --------------------------------------------------------------------------- HTML -> lines

class _Lines(HTMLParser):
    """Visible text of an HTML fragment as lines; ordered-list items get their number ("1- ")."""

    BREAKS = {"br", "p", "div", "li", "ol", "ul", "tr", "h1", "h2", "h3", "h4"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.counters: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.BREAKS:
            self.parts.append("\n")
        if tag == "ol":
            start = dict(attrs).get("start")
            self.counters.append(int(start) - 1 if start and start.isdigit() else 0)
        elif tag == "ul":
            self.counters.append(-1)
        elif tag == "li" and self.counters and self.counters[-1] >= 0:
            self.counters[-1] += 1
            self.parts.append(f"{self.counters[-1]}- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BREAKS:
            self.parts.append("\n")
        if tag in ("ol", "ul") and self.counters:
            self.counters.pop()

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_lines(fragment: str) -> list[str]:
    parser = _Lines()
    parser.feed(fragment)
    parser.close()
    out = []
    for raw in "".join(parser.parts).split("\n"):
        line = re.sub(r"\s+", " ", raw.replace("\xa0", " ")).strip()
        if line:
            out.append(_tidy_number(line))
    return out


def _tidy_number(line: str) -> str:
    """'1-&nbsp;text' / '1 - text' -> '1- text'; same for sub-paragraph letters."""
    letters = "|".join(re.escape(x) for x in sorted(textnorm.ABJAD, key=len, reverse=True))
    return re.sub(rf"^(\d+|{letters})\s*-\s*", r"\1- ", line)


# --------------------------------------------------------------------------- page -> articles

@dataclass
class Article:
    heading: str
    number: int
    lines: list[str]
    notes: list[str] = field(default_factory=list)  # amendment notes, one text per note
    applied: list[str] = field(default_factory=list)


_ITEM_SPLIT = re.compile(r'<div class="article_item(?=[ "])')
_HEADING = re.compile(r'<h3 class="center">(.*?)</h3>', re.S)
_BODY = re.compile(r'<div class="HTMLContainer">(.*?)</div>\s*<div class="article_btns">', re.S)
_NOTE = re.compile(r'<div class="article_item_popup">\s*<h3>.*?</h3>\s*<div class="HTMLContainer">(.*?)</div>', re.S)
_TITLE = re.compile(r'<h1 class="system_title">(.*?)</h1>', re.S)


def parse_page(page: str) -> tuple[str, list[Article]]:
    title_match = _TITLE.search(page)
    title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", title_match.group(1)))).strip() if title_match else ""
    articles: list[Article] = []
    for chunk in _ITEM_SPLIT.split(page)[1:]:
        heading_match = _HEADING.search(chunk)
        body_match = _BODY.search(chunk)
        if not heading_match or not body_match:
            raise AmendmentError("an article item without a heading or a text container")
        heading = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", heading_match.group(1)))).strip()
        number = textnorm.article_number(heading.removeprefix("المادة").strip())
        if number is None:
            raise AmendmentError(f"unrecognised article heading {heading!r}")
        notes = ["\n".join(html_lines(n)) for n in _NOTE.findall(chunk)]
        articles.append(Article(heading, number, html_lines(body_match.group(1)), notes))
    numbers = [a.number for a in articles]
    if numbers != list(range(1, len(numbers) + 1)):
        raise AmendmentError(f"articles are not numbered 1..{len(numbers)} in page order: {numbers}")
    return title, articles


# --------------------------------------------------------------------------- amendments

_DECREE = re.compile(r"المرسوم الملكي رقم \((م/\d+)\) وتاريخ ([\d/]+)هـ")
_TEXT_FOLLOWS = r"(?:لتكون|وتكون) (?:بالنص الآتي|على النحو الآتي):"


def _unquote(text: str) -> str:
    """The quoted new text of a note: outer quotes, the full stop after the closing quote and a
    trailing ellipsis ('...:....' = the rest of the article is unchanged) are removed."""
    text = text.strip().removeprefix('"').strip()
    text = re.sub(r'"\s*\.?\s*$', "", text).strip()
    return re.sub(r":\s*\.{2,}\s*$", ":", text)


def _flatten(text: str) -> tuple[str, list[int]]:
    """Text without harakat/tatweel (so "عُدلت" matches "عدلت") and, for every position in it,
    the position in the original text."""
    kept = [(i, ch) for i, ch in enumerate(text) if not textnorm._AR_MARKS.match(ch)]
    return "".join(ch for _, ch in kept), [i for i, _ in kept] + [len(text)]


def _new_lines(text: str) -> list[str]:
    return [_tidy_number(line.strip()) for line in _unquote(text).split("\n") if line.strip()]


def _paragraph_span(lines: list[str], n: int) -> tuple[int, int]:
    starts = [i for i, line in enumerate(lines) if re.match(rf"{n}- ", line)]
    if len(starts) != 1:
        raise AmendmentError(f"paragraph ({n}) found {len(starts)} times")
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines)) if re.match(rf"{n + 1}- ", lines[i])), len(lines))
    return start, end


def _first_paragraph(lines: list[str]) -> int:
    return next((i for i, line in enumerate(lines) if line.startswith("1- ")), len(lines))


def _replace_paragraph(lines: list[str], n: int, new: list[str]) -> list[str]:
    if not new or not new[0].startswith(f"{n}- "):
        raise AmendmentError(f"new text for paragraph ({n}) does not start with '{n}-'")
    start, end = _paragraph_span(lines, n)
    return lines[:start] + new + lines[end:]


def apply_note(lines: list[str], note: str) -> tuple[list[str], str]:
    """Apply one amendment note to an article's lines. Returns (new lines, what was done).
    The form is recognised on the note's first line (the operative sentence); the new text is
    what follows "بالنص الآتي:" / "على النحو الآتي:"."""
    body = note.strip().removeprefix("-").strip()
    flat, pos = _flatten(body)

    def match(pattern: str) -> re.Match[str] | None:
        return re.match(pattern, flat)

    def rest(m: re.Match[str]) -> str:
        return body[pos[m.end()]:]

    if match(r"[أا]لغيت هذه المادة"):
        return [body.rstrip(".") + "."], "repealed"

    if m := match(r"إضافة فقرة \((\d+)\) إلى هذه المادة[^\n]*?" + _TEXT_FOLLOWS):
        n = int(m.group(1))
        new = _new_lines(rest(m))
        if not new or not new[0].startswith(f"{n}- ") or any(x.startswith(f"{n}- ") for x in lines):
            raise AmendmentError(f"paragraph ({n}) to add is malformed or already present")
        if n > 1:
            _paragraph_span(lines, n - 1)  # the previous paragraph must exist
        return lines + new, f"paragraph ({n}) added"

    if m := match(r'إحلال كلمة "([^"]+)" محل كلمة "([^"]+)" الواردة في الفقرة \((\d+)\)'):
        new_word, old_word, n = m.group(1), m.group(2), int(m.group(3))
        start, end = _paragraph_span(lines, n)
        paragraph = "\n".join(lines[start:end])
        if paragraph.count(old_word) != 1:
            raise AmendmentError(f"'{old_word}' occurs {paragraph.count(old_word)} times in paragraph ({n})")
        new_paragraph = paragraph.replace(old_word, new_word).split("\n")
        return lines[:start] + new_paragraph + lines[end:], f"word replaced in paragraph ({n})"

    if m := match(r"تعديل ديباجة المادة[^\n]*?" + _TEXT_FOLLOWS):
        intro = [line for line in _unquote(rest(m)).split("\n") if line.strip()]
        return intro + lines[_first_paragraph(lines):], "introduction replaced"

    if m := match(r"عدلت الفقرة \((\d+)\) من هذه المادة[^\n]*?" + _TEXT_FOLLOWS):
        n = int(m.group(1))
        return _replace_paragraph(lines, n, _new_lines(rest(m))), f"paragraph ({n}) replaced"

    if m := match(r"صدر المرسوم[^\n]*?بتعديل التعريفات الآتية[^\n]*?" + _TEXT_FOLLOWS):
        done = []
        for entry in (e for e in rest(m).strip().split("\n") if e.strip()):
            new = _new_lines(entry)
            n = int(new[0].split("-", 1)[0])
            lines = _replace_paragraph(lines, n, new)
            done.append(n)
        return lines, "definitions replaced: " + ", ".join(f"({n})" for n in done)

    if m := match(r"عدلت هذه المادة[^\n]*?وذلك على النحو الآتي:\s*\n"):
        done = []
        for part in re.split(r"\n(?=[أ-ي]- )", "\n" + rest(m).strip()):
            if not part.strip():
                continue
            sub = re.sub(r"^[أ-ي]- ", "", part.strip())
            sub_flat, sub_pos = _flatten(sub)
            if re.match(r"تعديل ديباجة المادة، " + _TEXT_FOLLOWS, sub_flat):
                lines, what = apply_note(lines, sub)
            elif pm := re.match(r"تعديل الفقرة \((\d+)\)، " + _TEXT_FOLLOWS, sub_flat):
                n = int(pm.group(1))
                lines = _replace_paragraph(lines, n, _new_lines(sub[sub_pos[pm.end()]:]))
                what = f"paragraph ({n}) replaced"
            else:
                raise AmendmentError(f"unrecognised part of a multi-part amendment: {sub[:80]!r}")
            done.append(what)
        return lines, "; ".join(done)

    if m := match(r"عدلت هذه المادة[^\n]*?" + _TEXT_FOLLOWS):
        return _new_lines(rest(m)), "article replaced"

    raise AmendmentError(f"unrecognised amendment note: {body[:100]!r}")


def consolidate(page: str) -> tuple[str, list[Article], list[tuple[str, str]]]:
    """(extract text, articles with what was applied, decrees found)."""
    title, articles = parse_page(page)
    decrees: list[tuple[str, str]] = []
    for article in articles:
        for note in article.notes:
            for decree in _DECREE.findall(note):
                if decree not in decrees:
                    decrees.append(decree)
            try:
                article.lines, what = apply_note(article.lines, note)
            except AmendmentError as exc:
                raise AmendmentError(f"{article.heading}: {exc}") from exc
            article.applied.append(what)
    out = [title] if title else []
    for article in articles:
        out.append(article.heading)
        out.extend(article.lines)
    return "\n".join(out) + "\n", articles, decrees


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("page", type=Path, help="saved HTML of the BOE law page")
    parser.add_argument("out", type=Path, help="where to write the extract (under private/)")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover
        pass
    try:
        text, articles, decrees = consolidate(args.page.read_text(encoding="utf-8"))
    except AmendmentError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8", newline="\n")
    amended = [a for a in articles if a.applied]
    print(f"{len(articles)} articles, {len(amended)} amended")
    for a in amended:
        print(f"  Art. {a.number}: {'; '.join(a.applied)}")
    print("decrees applied: " + (", ".join(f"{d} ({date}H)" for d, date in decrees) or "none"))
    print(f"sha256 (normalised extract): {textnorm.sha256_text(text)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
