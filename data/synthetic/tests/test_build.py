"""End-to-end checks on a small-scale build: labels, determinism, FK integrity, defects."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

import pytest

from mizan_synth import taxonomy, validators as v
from mizan_synth.build import build_all
from mizan_synth.copyio import read_copy
from mizan_synth.model import NAMING_STYLES

from .conftest import TEST_SCALE, TEST_SEED

TEST_DBS = {"shifa_clinic", "masar_fintech"}
REPO_TAXONOMY = Path(__file__).resolve().parents[3] / "data" / "taxonomy" / "classification-taxonomy.json"


def _tree_hash(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _schema_columns(sql_text: str) -> dict[str, list[str]]:
    out = {}
    for m in re.finditer(r'CREATE TABLE "([^"]+)"\."([^"]+)" \((.*?)\n\);', sql_text, re.S):
        cols = [c.replace('""', '"') for c in re.findall(r'^ {4}"((?:[^"]|"")+)" ', m.group(3), re.M)]
        out[f"{m.group(1)}.{m.group(2)}"] = cols
    return out


_cache: dict[tuple[str, str], list] = {}


def _rows(built: Path, db: str, fq: str) -> list[list[str | None]]:
    key = (db, fq)
    if key not in _cache:
        _cache[key] = read_copy(built / db / "data" / f"{fq}.tsv")
    return _cache[key]


def _col_index(labels: dict, fq: str) -> dict[str, int]:
    schema, table = fq.split(".", 1)
    cols = [c["column"] for c in labels["columns"] if c["schema"] == schema and c["table"] == table]
    return {c: i for i, c in enumerate(cols)}


# ------------------------------------------------------------------ taxonomy copy
def test_packaged_taxonomy_equals_canonical():
    if not REPO_TAXONOMY.exists():
        pytest.skip("canonical taxonomy not available (e.g. inside the Docker build context)")
    assert taxonomy.taxonomy_bytes() == REPO_TAXONOMY.read_bytes()


# ------------------------------------------------------------------ structure & labels
def test_six_databases_and_splits(built, top_manifest):
    names = {d["database"] for d in top_manifest["databases"]}
    assert names == {"rawabi_retail", "shifa_clinic", "masar_fintech", "nawras_telecom", "manara_schools", "qafila_logistics"}
    splits = json.loads((built / "splits.json").read_text(encoding="utf-8"))
    assert set(splits["test"]) == TEST_DBS
    assert not set(splits["train"]) & set(splits["test"])
    assert set(splits["train"]) | set(splits["test"]) == names
    for d in top_manifest["databases"]:
        assert d["split"] == ("test" if d["database"] in TEST_DBS else "train")


def test_rawabi_size(top_manifest):
    rawabi = next(d for d in top_manifest["databases"] if d["database"] == "rawabi_retail")
    assert 25 <= rawabi["tables"] <= 35


def test_every_column_labelled_with_valid_taxonomy(built, labels):
    tax = taxonomy.load()
    for db, lab in labels.items():
        schema_cols = _schema_columns((built / db / "schema.sql").read_text(encoding="utf-8"))
        label_cols: dict[str, list[str]] = defaultdict(list)
        for c in lab["columns"]:
            label_cols[f"{c['schema']}.{c['table']}"].append(c["column"])
            assert c["type"] in tax.types, c
            assert c["pdpl"] in tax.pdpl_rank, c
            assert c["ndmo"] in tax.ndmo_rank, c
            assert set(c["flags"]) <= set(tax.flags), c
            assert c["identifier"] in tax.identifier_strength, c
            assert c["domain"] in tax.domains, c
            assert c["naming_style"] in NAMING_STYLES, c
            assert c["meaning_en"] and c["meaning_ar"], c
            assert all(t in tax.types for t in c["contains"]), c
            if any(f in taxonomy.SENSITIVE_FLAGS for f in c["flags"]):
                assert c["pdpl"] == "sensitive" and tax.ndmo_rank[c["ndmo"]] >= tax.ndmo_rank["secret"], c
            if not c["contains"] and "override_reason" not in c:
                t = tax.types[c["type"]]
                assert (c["pdpl"], c["ndmo"], set(c["flags"])) == (t.pdpl, t.ndmo, set(t.flags)), c
        assert dict(label_cols) == schema_cols, db
        # data files have exactly one value per labelled column
        for fq, cols in schema_cols.items():
            rows = _rows(built, db, fq)
            assert rows, f"{db}.{fq} is empty"
            assert all(len(r) == len(cols) for r in rows), f"{db}.{fq}"


def test_naming_style_coverage(labels):
    for split_dbs in (TEST_DBS, set(labels) - TEST_DBS):
        styles = {c["naming_style"] for db in split_dbs for c in labels[db]["columns"]}
        assert styles == set(NAMING_STYLES), (split_dbs, set(NAMING_STYLES) - styles)
    rawabi = {c["naming_style"] for c in labels["rawabi_retail"]["columns"]}
    assert rawabi == set(NAMING_STYLES)


def test_pdpl_category_coverage(labels):
    for db, lab in labels.items():
        cats = {c["pdpl"] for c in lab["columns"]}
        assert cats == {"non_personal", "personal", "sensitive"}, db


def test_csv_exports(built, labels):
    csv_labels = json.loads((built / "csv" / "labels.json").read_text(encoding="utf-8"))
    files = sorted({c["file"] for c in csv_labels["columns"]})
    assert 3 <= len(files) <= 4
    for f in files:
        with (built / "csv" / f).open(encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        header = [c["column"] for c in csv_labels["columns"] if c["file"] == f]
        assert rows[0] == header
        src = next(c["source_table"] for c in csv_labels["columns"] if c["file"] == f)
        assert len(rows) - 1 == len(_rows(built, "rawabi_retail", src))


# ------------------------------------------------------------------ determinism
def test_determinism_same_seed_same_bytes(built, tmp_path):
    only = ["shifa_clinic", "manara_schools"]
    build_all(TEST_SEED, tmp_path, scale=TEST_SCALE, only=only, quiet=True)
    for db in only:
        assert _tree_hash(tmp_path / db) == _tree_hash(built / db), db


def test_different_seed_differs(built, tmp_path):
    build_all(TEST_SEED + 1, tmp_path, scale=TEST_SCALE, only=["manara_schools"], quiet=True)
    a = json.loads((built / "manara_schools" / "manifest.json").read_text(encoding="utf-8"))["content_sha256"]
    b = json.loads((tmp_path / "manara_schools" / "manifest.json").read_text(encoding="utf-8"))["content_sha256"]
    assert a != b


def test_manifest_hashes_match_files(built, top_manifest):
    for d in top_manifest["databases"]:
        man = json.loads((built / d["database"] / "manifest.json").read_text(encoding="utf-8"))
        for f in man["files"]:
            assert hashlib.sha256((built / d["database"] / f["path"]).read_bytes()).hexdigest() == f["sha256"]


# ------------------------------------------------------------------ integrity
def test_foreign_keys(built, labels, quality):
    for db, lab in labels.items():
        q = quality[db]
        orphan_keys = {
            (r["schema"], r["table"], r["column"]): {json.dumps(k) for k in r["keys"]}
            for r in q["defects"]
            if r["kind"] == "orphan_fk"
        }
        recorded = {(u["table"], u["columns"][0]): u["orphans"] for u in q["undeclared_foreign_keys"]}
        for t in lab["tables"]:
            fq = f"{t['schema']}.{t['table']}"
            idx = _col_index(lab, fq)
            rows = _rows(built, db, fq)
            pk_i = idx[t["primary_key"][0]] if len(t["primary_key"]) == 1 else None
            for f in t["foreign_keys"]:
                pidx = _col_index(lab, f["references"])
                parent = {r[pidx[f["ref_columns"][0]]] for r in _rows(built, db, f["references"])}
                ci = idx[f["columns"][0]]
                orphans = [r for r in rows if r[ci] is not None and r[ci] not in parent]
                if f["declared"]:
                    assert not orphans, f"{db}.{fq}.{f['columns'][0]}: {len(orphans)} orphans on a declared FK"
                else:
                    assert len(orphans) == recorded[(fq, f["columns"][0])], f"{db}.{fq}"
                    want = orphan_keys.get((t["schema"], t["table"], f["columns"][0]), set())
                    if pk_i is not None:
                        got = {json.dumps(int(r[pk_i]) if r[pk_i].lstrip("-").isdigit() else r[pk_i]) for r in orphans}
                        assert got == want, f"{db}.{fq}"


def test_primary_keys_unique(built, labels):
    for db, lab in labels.items():
        for t in lab["tables"]:
            fq = f"{t['schema']}.{t['table']}"
            idx = _col_index(lab, fq)
            keys = [tuple(r[idx[k]] for k in t["primary_key"]) for r in _rows(built, db, fq)]
            assert len(keys) == len(set(keys)), f"{db}.{fq}"
            assert all(None not in k for k in keys), f"{db}.{fq}"


# ------------------------------------------------------------------ defects
def test_defect_rates_within_tolerance(quality):
    seen = set()
    for db, q in quality.items():
        for r in q["defects"]:
            seen.add(r["kind"])
            expected = round(r["rate_target"] * r["rows_total"])
            assert r["count"] <= expected, r | {"keys": "..."}
            if expected >= 5:
                assert r["count"] >= 0.8 * expected, r | {"keys": "..."}
                assert abs(r["rate_actual"] - r["rate_target"]) <= 0.2 * r["rate_target"] + 0.002
            assert r["count"] == len(r["keys"])
    assert seen == {"null", "duplicate", "invalid_checksum", "inconsistent_format", "mixed_date_format", "stale_record",
                    "out_of_range", "orphan_fk"}


def test_defects_are_really_in_the_data(built, labels, quality):
    checks = {"saudi_id": v.saudi_id_ok, "iban": v.saudi_iban_ok, "luhn": v.card_number_ok}
    for db, q in quality.items():
        lab = labels[db]
        pk_of = {f"{t['schema']}.{t['table']}": t["primary_key"] for t in lab["tables"]}
        for r in q["defects"]:
            fq = f"{r['schema']}.{r['table']}"
            pk = pk_of[fq]
            if len(pk) != 1 or not r["keys"]:
                continue
            idx = _col_index(lab, fq)
            by_key = {row[idx[pk[0]]]: row for row in _rows(built, db, fq)}
            if r["kind"] == "duplicate":
                for dup, orig in r["keys"]:
                    assert str(dup) in by_key and str(orig) in by_key
                continue
            if r["column"] is None:
                continue
            ci = idx[r["column"]]
            for k in r["keys"][:200]:
                val = by_key[str(k)][ci]
                if r["kind"] == "null":
                    assert val is None, (db, fq, k)
                elif r["kind"] == "invalid_checksum" and val is not None:
                    validator = "saudi_id"
                    if "iban" in r["column"].lower() or "aybaan" in r["column"] or r["column"] in ("virtualIban",):
                        validator = "iban"
                    if r["column"] in ("fld_a2",):
                        validator = "luhn"
                    assert not checks[validator](val.replace(" ", "")), (db, fq, k, val)


# ------------------------------------------------------------------ label/value coherence
_VALUE_CHECKS = {
    "national_id": lambda s: v.is_national_id(s),
    "iqama_number": lambda s: v.is_iqama(s),
    "iban": lambda s: v.saudi_iban_ok(s),
    "card_number": lambda s: v.card_number_ok(s),
    "email": lambda s: "@" in s,
    "phone": lambda s: v.saudi_phone_ok(s),
}


def test_values_match_their_labels(built, labels, quality):
    """Clean values of identifier-typed columns must validate as that type (defect rows excepted)."""
    for db, lab in labels.items():
        touched: dict[tuple[str, str], set[str]] = defaultdict(set)
        for r in quality[db]["defects"]:
            for k in r["keys"]:
                keys = k if r["kind"] == "duplicate" else [k]
                for kk in keys:
                    touched[(f"{r['schema']}.{r['table']}", r["column"] or "*")].add(str(kk))
        pk_of = {f"{t['schema']}.{t['table']}": t["primary_key"] for t in lab["tables"]}
        for c in lab["columns"]:
            check = _VALUE_CHECKS.get(c["type"])
            if not check or c["contains"] or c["naming_style"] == "json":
                continue
            fq = f"{c['schema']}.{c['table']}"
            idx = _col_index(lab, fq)
            pk = pk_of[fq]
            ci = idx[c["column"]]
            bad = []
            for row in _rows(built, db, fq):
                val = row[ci]
                if val is None:
                    continue
                key = row[idx[pk[0]]] if len(pk) == 1 else None
                if key is not None and (key in touched[(fq, c["column"])] or key in touched[(fq, "*")]):
                    continue
                if not check(val):
                    bad.append(val)
            assert not bad, f"{db}.{fq}.{c['column']} ({c['type']}): {bad[:3]}"


def test_free_text_annotations_point_at_real_spans(built, labels):
    entity_checks = {"phone": _VALUE_CHECKS["phone"], "national_id": v.saudi_id_ok, "iqama_number": v.saudi_id_ok,
                     "iban": v.saudi_iban_ok, "email": lambda s: "@" in s}
    tax = taxonomy.load()
    for db, lab in labels.items():
        path = built / db / "free_text_annotations.jsonl"
        pk_of = {f"{t['schema']}.{t['table']}": t["primary_key"] for t in lab["tables"]}
        n = 0
        for line in path.read_text(encoding="utf-8").splitlines()[:400]:
            a = json.loads(line)
            fq = f"{a['schema']}.{a['table']}"
            idx = _col_index(lab, fq)
            pk = pk_of[fq][0]
            row = next(r for r in _rows(built, db, fq) if r[idx[pk]] == str(a["key"]))
            text = row[idx[a["column"]]]
            assert text is not None
            col = next(c for c in lab["columns"] if c["schema"] == a["schema"] and c["table"] == a["table"]
                       and c["column"] == a["column"])
            for e in a["entities"]:
                assert e["type"] in tax.types
                assert e["type"] in col["contains"] or e["type"] == col["type"], (db, fq, a["column"], e["type"])
                span = text[e["start"] : e["end"]]
                assert span, (db, fq, a)
                if e["type"] in entity_checks:
                    assert entity_checks[e["type"]](span), (db, fq, span)
            n += 1
        assert n > 0, db


def test_usage_restrictions_present(quality):
    kinds = {r["kind"] for q in quality.values() for r in q["usage_restrictions"]}
    assert {"retention_exceeded", "marketing_not_consented", "prohibited_storage", "minors_data", "purpose_limited"} <= kinds
    for q in quality.values():
        for r in q["usage_restrictions"]:
            assert r["description_en"] and r["description_ar"] and r["rows_affected"] >= 0
