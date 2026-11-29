"""Normalise raw public metadata into processed/columns.jsonl and processed/freetext_pii.jsonl."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
OUT = ROOT / "processed"

LICENSES = {
    "bird_dev": "CC BY-SA 4.0",
    "spider": "CC BY-SA 4.0",
    "synthea_dictionary": "Apache-2.0",
    "gretel_pii_finance_en": "Apache-2.0",
}

# Gretel span label -> taxonomy type key. Notes record approximate mappings (see README gap list).
GRETEL_MAP = {
    "name": "full_name", "first_name": "name_part", "last_name": "name_part",
    "company": "company_identifier", "street_address": "street_address",
    "date": "timestamp", "time": "timestamp", "date_time": "timestamp",
    "date_of_birth": "date_of_birth", "phone_number": "phone", "email": "email",
    "swift_bic_code": "company_identifier", "bank_routing_number": "company_identifier",
    "customer_id": "username_or_account", "employee_id": "employee_id",
    "bban": "iban", "iban": "iban", "credit_card_number": "card_number",
    "credit_card_security_code": "credential_secret", "account_pin": "credential_secret",
    "password": "credential_secret", "api_key": "credential_secret",
    "passport_number": "passport_number", "ssn": "national_id",
    "driver_license_number": "national_id",  # taxonomy gap: no driver-licence type
    "ipv4": "ip_address", "ipv6": "ip_address", "user_name": "username_or_account",
    "local_latlng": "geolocation",
}
GRETEL_NOTE = {
    "ssn": "foreign national identifier mapped to national_id (approximate)",
    "driver_license_number": "taxonomy gap: no driver-licence type; mapped to national_id (approximate)",
    "bank_routing_number": "identifies a bank, not a person",
    "swift_bic_code": "identifies a bank, not a person",
    "company": "organisation name, non-personal",
}

PII_RE = [re.compile(p) for p in (
    r"[\w.+-]+@[\w-]+\.[\w.-]+",           # email
    r"\+?\d[\d\s().-]{7,}\d",              # phone / long numbers
    r"\b\d{9,}\b",
)]


def norm_name(s: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s.strip())
    s = re.sub(r"[^0-9A-Za-z؀-ۿ]+", "_", s).strip("_").lower()
    return s


def looks_personal(v: str) -> bool:
    return any(r.search(v) for r in PII_RE)


def clean_text(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("﻿", "")).strip()


def enum_examples(value_description: str) -> list[str]:
    """Pull short enumerated codes like 'F: female; M: male' from BIRD value descriptions."""
    out = []
    for m in re.finditer(r"(?:^|[;\n,]\s*)([^\s:;,]{1,20})\s*:\s*[A-Za-z]", value_description or ""):
        v = m.group(1).strip("'\" ")
        if v and v.lower() not in ("commonsense", "evidence", "e.g", "note", "ps") and not looks_personal(v):
            out.append(v)
    seen, res = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            res.append(v)
    return res[:5]


def cid(source: str, db: str, table: str, col: str) -> str:
    return "c_" + hashlib.sha1(f"{source}|{db}|{table}|{col}".encode()).hexdigest()[:12]


def row(source, db, table, col, dtype, desc, examples, extra=None):
    r = {
        "id": cid(source, db, table, col),
        "source_dataset": source, "database": db, "table": table, "column": col,
        "column_norm": norm_name(col),
        "data_type": (dtype or "").lower() or None,
        "description": clean_text(desc) or None,
        "value_examples": examples[:5],
        "language": "en", "license": LICENSES[source],
    }
    if extra:
        r.update(extra)
    return r


def read_bird():
    base = RAW / "bird_dev"
    for csvp in sorted(base.glob("*/database_description/*.csv")):
        db, table = csvp.parts[-3], csvp.stem
        raw = csvp.read_bytes()
        text = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        for rec in csv.DictReader(io.StringIO(text)):
            col = clean_text(rec.get("original_column_name"))
            if not col:
                continue
            parts = [clean_text(rec.get("column_description")), clean_text(rec.get("value_description"))]
            desc = " | ".join(p for p in parts if p)
            ex = enum_examples(rec.get("value_description") or "")
            extra = {"name_expanded": clean_text(rec.get("column_name")) or None}
            yield row("bird_dev", db, table, col, rec.get("data_format"), desc, ex, extra)


def read_spider():
    data = json.loads((RAW / "spider" / "tables.json").read_text(encoding="utf-8"))
    for d in data:
        db = d["db_id"]
        tables = d["table_names_original"]
        for (ti, cname), (_, nl), ctype in zip(d["column_names_original"], d["column_names"], d["column_types"]):
            if ti < 0:
                continue
            yield row("spider", db, tables[ti], cname, ctype, None, [], {"name_expanded": nl or None})


def read_synthea():
    text = (RAW / "synthea_dictionary" / "CSV-File-Data-Dictionary.md").read_text(encoding="utf-8")
    table = None
    for line in text.splitlines():
        m = re.match(r"^# (.+)$", line)
        if m:
            table = m.group(1).strip().replace(" ", "_").lower()
            continue
        if table and line.startswith("|") and "Column Name" not in line and not line.startswith("|-"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5 and cells[1]:
                dtype = re.sub(r"`", "", cells[2])
                name = re.sub(r"\s*<br\s*/?>.*$", "", cells[1]).strip("` ")
                yield row("synthea_dictionary", "synthea", table, name, dtype,
                          re.sub(r"`", "", cells[4]), [])


def build_columns():
    seen, rows = set(), []
    for gen in (read_bird, read_spider, read_synthea):
        for r in gen():
            key = (r["source_dataset"], r["database"], r["table"].lower(), r["column_norm"])
            if key in seen or not r["column_norm"]:
                continue
            seen.add(key)
            rows.append(r)
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "columns.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    dbs = defaultdict(set)
    for r in rows:
        dbs[r["source_dataset"]].add(r["database"])
    print(f"columns.jsonl: {len(rows)} columns, {sum(len(v) for v in dbs.values())} databases")
    for k, v in dbs.items():
        print(f"  {k}: {len(v)} dbs, {sum(1 for r in rows if r['source_dataset'] == k)} cols")


# Gretel's synthetic text contains made-up credentials in real vendor formats (AWS, Google,
# GitHub, Stripe, Slack). They are fake, but secret scanners would flag the public repo, so the
# vendor prefix is replaced by one of the same length: span offsets stay valid and the string
# still reads as a credential.
TOKEN_DEFUSE = [
    (re.compile(r"AKIA(?=[0-9A-Z]{16})"), "FAKE"),
    (re.compile(r"AIza(?=[0-9A-Za-z_-]{35})"), "FAKE"),
    (re.compile(r"gh([pousr])_(?=[A-Za-z0-9]{36})"), "fke_"),
    (re.compile(r"sk_live_"), "sk_fake_"),
    (re.compile(r"xox[abposr]-"), "fake-"),
    (re.compile(r"sq0(?=(atp|csp|idp)-)"), "FAK"),
    (re.compile(r"EAAA(?=[A-Za-z0-9+=-]{40})"), "FAKE"),
    (re.compile(r"SG\.(?=[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,})"), "FK."),
]


def defuse_tokens(text: str) -> str:
    for pattern, repl in TOKEN_DEFUSE:
        text = pattern.sub(repl, text)
    return text


def defuse_api_key_spans(text: str, spans: list[dict]) -> str:
    """Every span Gretel labels api_key is a made-up key in some vendor's format (SendGrid,
    Square, ...). Its first four characters become FAKE, everywhere the key occurs, so no
    vendor pattern matches and every offset stays valid."""
    for s in spans:
        key = text[s["start"]:s["end"]]
        if s["label"] == "api_key" and len(key) >= 12 and not key.startswith("FAKE"):
            text = text.replace(key, "FAKE" + key[4:])
    return text


def build_freetext(limit=3000):
    t = pq.read_table(RAW / "gretel_pii_finance_en" / "English_train.parquet").to_pylist()
    by_type = defaultdict(list)
    for r in t:
        r["generated_text"] = defuse_tokens(r["generated_text"])
        text = r["generated_text"]
        if not (80 <= len(text) <= 1800):
            continue
        try:
            spans = json.loads(r["pii_spans"])
        except Exception:
            continue
        good = []
        for s in spans:
            if s["label"] not in GRETEL_MAP or not (0 <= s["start"] < s["end"] <= len(text)):
                good = None
                break
            good.append(s)
        if not good:
            continue
        r["generated_text"] = defuse_api_key_spans(r["generated_text"], good)
        by_type[r["document_type"]].append((r, good))
    picked, order = [], sorted(by_type)
    idx = {k: 0 for k in order}
    while len(picked) < limit and any(idx[k] < len(by_type[k]) for k in order):
        for k in order:
            if idx[k] < len(by_type[k]) and len(picked) < limit:
                picked.append(by_type[k][idx[k]])
                idx[k] += 1
    n_span, labels = 0, Counter()
    with (OUT / "freetext_pii.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for i, (r, spans) in enumerate(picked):
            out_spans = []
            for s in spans:
                tk = GRETEL_MAP[s["label"]]
                o = {"start": s["start"], "end": s["end"], "text": r["generated_text"][s["start"]:s["end"]],
                     "source_label": s["label"], "type": tk}
                if s["label"] in GRETEL_NOTE:
                    o["note"] = GRETEL_NOTE[s["label"]]
                out_spans.append(o)
                labels[tk] += 1
            n_span += len(out_spans)
            f.write(json.dumps({
                "id": f"ft_{i:05d}", "source_dataset": "gretel_pii_finance_en", "language": "en",
                "document_type": r["document_type"], "domain": r["domain"], "text": r["generated_text"],
                "spans": out_spans, "license": "Apache-2.0",
            }, ensure_ascii=False) + "\n")
    print(f"freetext_pii.jsonl: {len(picked)} rows, {n_span} spans, {len(by_type)} document types")
    print("  span types:", dict(labels.most_common()))


if __name__ == "__main__":
    build_columns()
    build_freetext()
    sys.exit(0)
