"""Bilingual fuzzy matching over everything a question can name.

An index per question (cached on the `ToolContext`) holds the tables, columns (with their meaning
and data-type names), domains and sources of the catalog, the processing activities (name, key,
owner, department, systems, recipients, purpose), the owners of activities and safeguards, the
safeguards of the action board, and the taxonomy's data types and special flags. A query matches
an entry by shared tokens, weighted by how rare the token is, after:

- Arabic folding, article stripping and a light stem (`هويات` ~ `هوية`, `موظفين` ~ `موظف`);
- English singulars and common abbreviations (`nid`, `dob`, `cust`, `emp`, `addr`, `tel`…);
- the glossary's Arabic-to-English expansions (`العملاء` -> customer) and a few synonyms;
- close spellings (`custmer`, `nationl`) and compact names (`custnid` ~ `cust_nid`).

Entries carry weighted texts: a table's own name counts more than its domain, a column's name
more than its meaning. Nothing here sees data values.
"""

from __future__ import annotations

import difflib
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.modules.assistant.taxonomy import FLAG_SYNONYMS, SYNONYMS, flag_names, types
from app.modules.assistant.text import ARABIC_STOP, ENGLISH_STOP, GLOSSARY, singular, tokens

# Abbreviations and synonyms found in column and table names, both ways where it helps.
ABBREVIATIONS: dict[str, tuple[str, ...]] = {
    "nid": ("national", "id"),
    "dob": ("birth", "date"),
    "bday": ("birth",),
    "addr": ("address",),
    "tel": ("phone",),
    "mob": ("mobile", "phone"),
    "msisdn": ("phone", "mobile"),
    "cust": ("customer",),
    "emp": ("employee",),
    "staff": ("employee",),
    "acct": ("account",),
    "acc": ("account",),
    "txn": ("transaction",),
    "trx": ("transaction",),
    "amt": ("amount",),
    "qty": ("quantity",),
    "dept": ("department",),
    "mgr": ("manager",),
    "msg": ("message",),
    "pwd": ("password",),
    "passwd": ("password",),
    "geo": ("location",),
    "lat": ("location", "gps"),
    "lng": ("location", "gps"),
    "lon": ("location", "gps"),
    "sal": ("salary",),
    "iqm": ("iqama",),
    "ref": ("reference",),
    "num": ("number",),
    "mobile": ("phone",),
    "telephone": ("phone",),
    "cellphone": ("phone",),
    "mail": ("email",),
    "medical": ("health",),
    "diagnosis": ("health",),
    "wage": ("salary",),
    "pay": ("salary", "payroll"),
    "religious": ("religion",),
    "belief": ("religion",),
    "gps": ("location",),
    "dpia": ("dpia", "impact"),
    "safeguard": ("mitigation", "action"),
    "mitigation": ("safeguard", "action"),
    "control": ("safeguard",),
}

# Arabic words for business objects and data kinds beyond the shared glossary.
_ARABIC_MORE: dict[str, tuple[str, ...]] = {
    "هويه": ("national", "id", "identity"),
    "هوي": ("national", "id", "identity"),
    "جوال": ("phone", "mobile"),
    "هاتف": ("phone",),
    "بريد": ("email",),
    "ميلاد": ("birth",),
    "ديانه": ("religion",),
    "دين": ("religion",),
    "معتقد": ("religion", "belief"),
    "صحه": ("health",),
    "صحي": ("health",),
    "طبي": ("health", "medical"),
    "موقع": ("location",),
    "بطاقه": ("card",),
    "بطاق": ("card",),
    "حساب": ("account",),
    "بنك": ("bank", "iban"),
    "جنسيه": ("nationality",),
    "جنس": ("gender",),
    "اسم": ("name",),
    "اسماء": ("name",),
    "مدير": ("manager",),
    "مرتجع": ("return",),
    "شكوي": ("complaint", "ticket"),
    "كلمه": ("password",),
    "مرور": ("password",),
    "اقامه": ("iqama",),
    "جواز": ("passport",),
    "عنوان": ("address",),
    "راتب": ("salary",),
    "رواتب": ("salary", "payroll"),
    "مسير": ("payroll",),
    "ضابط": ("safeguard", "mitigation"),
    "ضوابط": ("safeguard", "mitigation"),
    "اجراء": ("action", "safeguard"),
    "اجراءات": ("action", "safeguard"),
    "مالك": ("owner",),
    "مسوول": ("owner",),
}

_ARABIC = re.compile(r"[ء-ي]")
# Words that say "data" without naming anything; they would match every domain called
# "... data" (بيانات الأعمال) and are left out of matching.
_GENERIC = frozenset({"data", "information", "بيانات", "بيان", "معلومات", "معلومه"})
_ARABIC_SUFFIXES = ("ات", "ون", "ين", "ه", "ي")
_COMPACT = re.compile(r"[^0-9a-z؀-ۿ]+")


def stem_ar(token: str) -> str:
    """A light Arabic stem (folded input): up to two plural, feminine or adjective suffixes
    off, so the singular, plural and adjective forms meet (هويات, هويه and هويه -> هو)."""
    for _ in range(2):
        for suffix in _ARABIC_SUFFIXES:
            if token.endswith(suffix) and len(token) - len(suffix) >= 2:
                token = token[: -len(suffix)]
                break
        else:
            break
    return token


def compact(text: str) -> str:
    return _COMPACT.sub("", text.lower())


def norm_tokens(text: str) -> set[str]:
    """Match tokens of a text: folded, without stop words, with singulars, stems, abbreviation
    and glossary expansions."""
    out: set[str] = set()
    for token in tokens(text):
        if token in ENGLISH_STOP or token in ARABIC_STOP or token in _GENERIC or len(token) < 2:
            continue
        if _ARABIC.match(token):
            stem = stem_ar(token)
            out.update((token, stem))
            for key in (token, stem):
                out.update(GLOSSARY.get(key, ()))
                out.update(_ARABIC_MORE.get(key, ()))
            continue
        base = singular(token)
        out.update((token, base))
        out.update(ABBREVIATIONS.get(token, ()))
        out.update(ABBREVIATIONS.get(base, ()))
    return out


@dataclass(frozen=True)
class Entry:
    kind: str  # table | column | domain | source | activity | owner | safeguard | type | flag
    id: str
    label: str
    weights: dict[str, float]  # token -> weight of the text it came from
    names: tuple[str, ...]  # compact names (for "written as one word" matches)
    info: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Hit:
    entry: Entry
    score: float
    matched: tuple[str, ...]  # query tokens that matched


def entry(
    kind: str,
    entry_id: str,
    label: str,
    texts: Iterable[tuple[str, float]],
    names: Iterable[str] = (),
    **info: Any,
) -> Entry:
    weights: dict[str, float] = {}
    for text, weight in texts:
        if not text:
            continue
        for token in norm_tokens(text):
            weights[token] = max(weights.get(token, 0.0), weight)
    compacts = tuple(c for c in (compact(n) for n in names) if len(c) >= 4)
    return Entry(kind, entry_id, label, weights, compacts, dict(info))


class Index:
    """Weighted token index over entries; IDF per token across all entries."""

    def __init__(self, entries: list[Entry]) -> None:
        self.entries = entries
        df: Counter[str] = Counter()
        for e in entries:
            df.update(e.weights)
        total = max(1, len(entries))
        self.idf = {t: math.log(1 + total / n) for t, n in df.items()}
        self.vocab = sorted(self.idf)

    def _close(self, token: str) -> list[tuple[str, float]]:
        if len(token) < 4 or token in self.idf:
            return []
        cutoff = 0.84 if not _ARABIC.match(token) else 0.8
        found = difflib.get_close_matches(token, self.vocab, n=3, cutoff=cutoff)
        return [(f, difflib.SequenceMatcher(None, token, f).ratio()) for f in found]

    def search(
        self,
        query: str,
        *,
        kinds: Iterable[str] | None = None,
        limit: int = 8,
        min_score: float = 0.9,
    ) -> list[Hit]:
        wanted = set(kinds) if kinds else None
        q_tokens = norm_tokens(query)
        close = {t: self._close(t) for t in q_tokens}
        q_compact = compact(query)
        hits: list[Hit] = []
        for e in self.entries:
            if wanted is not None and e.kind not in wanted:
                continue
            score = 0.0
            matched: list[str] = []
            for t in q_tokens:
                weight = e.weights.get(t)
                if weight:
                    score += self.idf.get(t, 1.0) * weight
                    matched.append(t)
                    continue
                for alt, ratio in close[t]:
                    alt_weight = e.weights.get(alt)
                    if alt_weight:
                        score += 0.8 * ratio * self.idf.get(alt, 1.0) * alt_weight
                        matched.append(t)
                        break
            if e.names and any(n in q_compact for n in e.names):
                score += 3.0
                matched.append("=name")
            if score >= min_score:
                hits.append(Hit(e, round(score, 2), tuple(sorted(set(matched)))))
        hits.sort(key=lambda h: (-h.score, h.entry.label))
        return hits[:limit]


# ---------------------------------------------------------------- the taxonomy (static)
_TAXONOMY_INDEX: Index | None = None


def taxonomy_index() -> Index:
    """Data types and special flags with their bilingual names and everyday synonyms."""
    global _TAXONOMY_INDEX  # noqa: PLW0603 - built once, the taxonomy is static
    if _TAXONOMY_INDEX is None:
        entries: list[Entry] = []
        for info in types().values():
            if info.key in ("unknown", "timestamp", "public_info", "internal_reference"):
                continue
            texts = [(info.key.replace("_", " "), 1.0), (info.en, 1.0), (info.ar, 1.0)]
            texts.extend((w, 1.0) for w in SYNONYMS.get(info.key, ()))
            entries.append(
                entry("type", info.key, info.en, texts, names=(info.key,), ar=info.ar, en=info.en)
            )
        for key, names in flag_names().items():
            texts = [(key, 1.0), (names["en"], 1.0), (names["ar"], 1.0)]
            texts.extend((w, 1.0) for w in FLAG_SYNONYMS.get(key, ()))
            entries.append(entry("flag", key, names["en"], texts, ar=names["ar"], en=names["en"]))
        _TAXONOMY_INDEX = Index(entries)
    return _TAXONOMY_INDEX


def match_types(text: str, *, limit: int = 4) -> list[str]:
    """Data types a phrase talks about by meaning ("religion" -> religion_or_belief), for when
    the exact phrase lookup found none. Keeps hits close to the best one."""
    hits = [h for h in taxonomy_index().search(text, kinds=("type",), limit=limit) if h.matched]
    if not hits:
        return []
    best = hits[0].score
    return [h.entry.id for h in hits if h.score >= max(1.2, 0.75 * best)]


def match_flags(text: str) -> list[str]:
    hits = taxonomy_index().search(text, kinds=("flag",), limit=3, min_score=1.2)
    if not hits:
        return []
    best = hits[0].score
    return [h.entry.id for h in hits if h.score >= 0.8 * best]
