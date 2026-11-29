"""Controlled data-quality defect injection.

Each ``DefectSpec`` on a table is applied once, after the clean rows are
generated and before they are written. Every touched row is recorded (by
primary key) in the database's ``quality_defects.json`` manifest so the
platform's quality checks can be scored for precision/recall.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from . import validators as v
from .gen import AS_OF, MOBILE_VARIANTS, AR_DIGITS, Gen, to_hijri
from .model import DefectSpec, Table

DIMENSION = {
    "null": "completeness",
    "duplicate": "uniqueness",
    "invalid_checksum": "validity",
    "inconsistent_format": "consistency",
    "mixed_date_format": "consistency",
    "stale_record": "timeliness",
    "out_of_range": "accuracy",
    "orphan_fk": "integrity",
}

DESCRIPTION = {
    "null": ("Required value missing", "قيمة مطلوبة مفقودة"),
    "duplicate": ("Duplicate record of an existing entity (slightly varied)", "سجل مكرر لكيان موجود (مع اختلاف طفيف)"),
    "invalid_checksum": ("Identifier fails its check-digit validation", "المعرّف لا يجتاز التحقق من رقم التحقق"),
    "inconsistent_format": ("Value stored in a non-standard format", "القيمة مخزنة بصيغة غير موحدة"),
    "mixed_date_format": ("Date stored as text in mixed formats (incl. Hijri)", "تاريخ مخزن كنص بصيغ مختلفة (منها الهجري)"),
    "stale_record": ("Record not updated for many years", "سجل لم يُحدّث منذ سنوات"),
    "out_of_range": ("Value outside the plausible range", "قيمة خارج النطاق المعقول"),
    "orphan_fk": ("Reference to a parent row that does not exist (undeclared FK)", "مرجع إلى سجل غير موجود (مفتاح أجنبي غير معرّف)"),
}

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def apply(table: Table, rows: list[list], specs: list[DefectSpec], gen: Gen) -> list[dict]:
    records: list[dict] = []
    for spec in specs:
        n_before = len(rows)
        keys = _APPLY[spec.kind](table, rows, spec, gen)
        en, ar = DESCRIPTION[spec.kind]
        records.append(
            {
                "schema": table.schema,
                "table": table.name,
                "column": spec.column,
                "kind": spec.kind,
                "dimension": DIMENSION[spec.kind],
                "rate_target": spec.rate,
                "rows_total": n_before,
                "count": len(keys),
                "rate_actual": round(len(keys) / n_before, 5) if n_before else 0.0,
                "description_en": spec.params.get("en", en),
                "description_ar": spec.params.get("ar", ar),
                "keys": keys,
            }
        )
    return records


def _pick(rows: list[list], spec: DefectSpec, gen: Gen, eligible) -> list[int]:
    idx = [i for i, r in enumerate(rows) if eligible(r)]
    k = min(len(idx), round(spec.rate * len(rows)))
    chosen = gen.rng.sample(idx, k) if k else []
    chosen.sort()
    return chosen


def _null(table, rows, spec, gen):
    col = table.col(spec.column)
    if col.nn:
        raise ValueError(f"{table.fq}.{col.name}: cannot null a NOT NULL column")
    ci = table.idx(spec.column)
    chosen = _pick(rows, spec, gen, lambda r: r[ci] is not None)
    for i in chosen:
        rows[i][ci] = None
    return [table.key_of(rows[i]) for i in chosen]


def _corrupt_digit(value: str, pos: int, gen: Gen) -> str:
    d = int(value[pos])
    nd = (d + 1 + gen.rng.randrange(8)) % 10
    return value[:pos] + str(nd) + value[pos + 1 :]


def _invalid_checksum(table, rows, spec, gen):
    ci = table.idx(spec.column)
    kind = spec.params.get("validator", "saudi_id")
    check = {"saudi_id": v.saudi_id_ok, "iban": v.saudi_iban_ok, "luhn": v.card_number_ok}[kind]
    chosen = _pick(rows, spec, gen, lambda r: isinstance(r[ci], str) and check(r[ci]))
    for i in chosen:
        val = rows[i][ci]
        pos = len(val) - 1 if kind != "iban" else 6 + gen.rng.randrange(18)
        bad = _corrupt_digit(val, pos, gen)
        while check(bad):  # pragma: no cover - single-digit changes always break these checks
            bad = _corrupt_digit(val, pos, gen)
        rows[i][ci] = bad
    return [table.key_of(rows[i]) for i in chosen]


def _fmt_value(fmt: str, val: str, gen: Gen) -> str:
    if fmt == "phone":
        return gen.choice(MOBILE_VARIANTS)(val) if v.saudi_mobile_ok(val) and val.startswith("05") else val
    if fmt == "phone_local":  # canonical +966..., variants drop to local forms
        local = "0" + val[4:] if val.startswith("+966") else val
        return gen.choice(MOBILE_VARIANTS[1:] + (lambda m: m,))(local)
    if fmt == "iban_spaces":
        return " ".join(val[i : i + 4] for i in range(0, len(val), 4))
    if fmt == "upper":
        return val.upper()
    if fmt == "lower":
        return val.lower()
    if fmt == "arabic_digits":
        return val.translate(AR_DIGITS)
    if fmt == "strip_al":
        return val.replace("Al-", gen.choice(("Al ", "Al", "AL-", "El-", "al ")))
    if fmt == "padded":
        return f"  {val} "
    raise ValueError(fmt)


def _inconsistent_format(table, rows, spec, gen):
    ci = table.idx(spec.column)
    fmt = spec.params["fmt"]
    chosen = _pick(rows, spec, gen, lambda r: isinstance(r[ci], str) and r[ci] != "")
    out = []
    for i in chosen:
        new = _fmt_value(fmt, rows[i][ci], gen)
        if new != rows[i][ci]:
            rows[i][ci] = new
            out.append(table.key_of(rows[i]))
    return out


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _mixed_date(table, rows, spec, gen):
    ci = table.idx(spec.column)
    chosen = _pick(rows, spec, gen, lambda r: isinstance(r[ci], str) and _DATE_RE.match(r[ci]) is not None)
    for i in chosen:
        y, m, d = (int(x) for x in _DATE_RE.match(rows[i][ci]).groups())
        dt = date(y, m, d)
        style = gen.rng.randrange(6)
        if style == 0:
            s = dt.strftime("%d/%m/%Y")
        elif style == 1:
            s = dt.strftime("%m-%d-%Y")
        elif style == 2:
            s = dt.strftime("%Y/%m/%d")
        elif style == 3:
            s = f"{dt.day:02d}-{_MONTHS[dt.month - 1]}-{dt.year}"
        elif style == 4:
            h = to_hijri(dt)
            s = f"{h[8:10]}/{h[5:7]}/{h[0:4]} هـ"
        else:
            s = dt.strftime("%Y%m%d")
        rows[i][ci] = s
    return [table.key_of(rows[i]) for i in chosen]


def _parse_dt(s: str) -> datetime | None:
    m = _DATE_RE.match(s or "")
    if not m:
        return None
    if len(s) >= 19:
        return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
    return datetime(*(int(x) for x in m.groups()))


def _fmt_like(template: str, dt: datetime) -> str:
    if len(template) >= 19:
        return dt.strftime("%Y-%m-%d %H:%M:%S") + template[19:]
    return dt.strftime("%Y-%m-%d")


def _stale(table, rows, spec, gen):
    ci = table.idx(spec.column)
    years = spec.params.get("years", (6, 12))
    also = [table.idx(c) for c in spec.params.get("also", ())]
    chosen = _pick(rows, spec, gen, lambda r: isinstance(r[ci], str))
    for i in chosen:
        old = datetime.combine(AS_OF, datetime.min.time()) - timedelta(
            days=gen.rng.randint(years[0] * 365, years[1] * 365), seconds=gen.rng.randrange(86400)
        )
        rows[i][ci] = _fmt_like(rows[i][ci], old)
        for aj in also:
            cur = _parse_dt(rows[i][aj]) if isinstance(rows[i][aj], str) else None
            if cur is not None and cur > old:
                rows[i][aj] = _fmt_like(rows[i][aj], old - timedelta(days=gen.rng.randint(30, 900)))
    return [table.key_of(rows[i]) for i in chosen]


def _out_of_range(table, rows, spec, gen):
    cols = spec.params.get("columns") or [spec.column]
    cis = [table.idx(c) for c in cols]
    values = spec.params["values"]
    chosen = _pick(rows, spec, gen, lambda r: all(r[c] is not None for c in cis))
    for i in chosen:
        val = gen.choice(values)
        if len(cis) == 1:
            rows[i][cis[0]] = val
        else:
            for c, x in zip(cis, val, strict=True):
                rows[i][c] = x
    return [table.key_of(rows[i]) for i in chosen]


def _orphan(table, rows, spec, gen):
    ci = table.idx(spec.column)
    start = spec.params["start"]
    chosen = _pick(rows, spec, gen, lambda r: r[ci] is not None)
    for i in chosen:
        rows[i][ci] = start + gen.rng.randrange(1, 50_000)
    return [table.key_of(rows[i]) for i in chosen]


def _mutate(fmt: str, val, gen: Gen):
    if val is None or not isinstance(val, str):
        return val
    if fmt == "phone":
        return _fmt_value("phone", val, gen)
    if fmt == "space":
        parts = val.split(" ")
        return "  ".join(parts) if len(parts) > 1 else val + " "
    if fmt == "upper":
        return val.upper()
    if fmt == "typo" and len(val) > 4:
        j = gen.rng.randrange(1, len(val) - 1)
        return val[:j] + val[j + 1] + val[j] + val[j + 2 :]
    if fmt == "drop":
        return None
    return val


def _duplicate(table, rows, spec, gen):
    if len(table.pk) != 1:
        raise ValueError(f"{table.fq}: duplicates need a single-column PK")
    pk_i = table.idx(table.pk[0])
    mutate = {table.idx(c): f for c, f in spec.params.get("mutate", {}).items()}
    n = len(rows)
    k = round(spec.rate * n)
    originals = sorted(gen.rng.sample(range(n), k)) if k else []
    next_id = max(r[pk_i] for r in rows) + 1
    out = []
    for oi in originals:
        new = list(rows[oi])
        new[pk_i] = next_id
        for ci, fmt in mutate.items():
            if gen.chance(0.7):
                new[ci] = _mutate(fmt, new[ci], gen)
        rows.append(new)
        out.append([next_id, rows[oi][pk_i]])
        next_id += 1
    return out  # [duplicate_key, original_key]


_APPLY = {
    "null": _null,
    "invalid_checksum": _invalid_checksum,
    "inconsistent_format": _inconsistent_format,
    "mixed_date_format": _mixed_date,
    "stale_record": _stale,
    "out_of_range": _out_of_range,
    "orphan_fk": _orphan,
    "duplicate": _duplicate,
}
