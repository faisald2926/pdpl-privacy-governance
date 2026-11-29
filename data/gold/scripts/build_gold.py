"""Merge hand-written label files with the taxonomy into public_gold_v1.jsonl, then split by database.

Inputs : candidates.jsonl (select_sample.py), labels/part*.tsv (one line per candidate, same order)
         ../taxonomy/classification-taxonomy.json
Outputs: public_gold_v1.jsonl, splits.json, public_gold_v1_test.jsonl, CHECKSUMS, README.md

Label line format (tab separated):
  column <TAB> type <TAB> confidence(h|m|l) <TAB> overrides|- <TAB> rationale
Overrides (comma separated): pdpl=<key> ndmo=<key> identifier=<key> flags+=<flag>
Derived fields come from the taxonomy type defaults, then overrides, then the sensitive_floor rule.
"""
from __future__ import annotations

import glob
import hashlib
import itertools
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

GOLD = Path(__file__).resolve().parent.parent
TAX = json.loads((GOLD.parent / "taxonomy" / "classification-taxonomy.json").read_text(encoding="utf-8"))
TYPES = {t["key"]: t for t in TAX["types"]}
PDPL_RANK = {c["key"]: c["rank"] for c in TAX["pdpl_categories"]}
NDMO_RANK = {c["key"]: c["rank"] for c in TAX["ndmo_levels"]}
ART_1_11 = {"health", "genetic", "biometric", "criminal", "belief", "ethnic", "parent_unknown"}
CONF = {"h": "high", "m": "medium", "l": "low"}
SEED_RANGE = 4000


def load_candidates():
    return [json.loads(l) for l in (GOLD / "candidates.jsonl").read_text(encoding="utf-8").splitlines()]


def load_labels():
    out = []
    for p in sorted(glob.glob(str(GOLD / "labels" / "part*.tsv"))):
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(line.split("\t"))
    return out


def derive(tkey: str, overrides: str) -> dict:
    t = TYPES[tkey]
    pdpl, ndmo, ident, flags = t["pdpl"], t["ndmo"], t["identifier"], list(t["flags"])
    if overrides and overrides != "-":
        for tok in overrides.split(","):
            tok = tok.strip()
            if tok.startswith("flags+="):
                f = tok.split("=", 1)[1]
                if f not in flags:
                    flags.append(f)
            elif tok.startswith("pdpl="):
                pdpl = tok.split("=", 1)[1]
            elif tok.startswith("ndmo="):
                ndmo = tok.split("=", 1)[1]
            elif tok.startswith("identifier="):
                ident = tok.split("=", 1)[1]
            else:
                raise ValueError(f"bad override {tok!r}")
    if set(flags) & ART_1_11:
        pdpl = "sensitive"
        if NDMO_RANK[ndmo] < NDMO_RANK["secret"]:
            ndmo = "secret"
    return {"type": tkey, "pdpl": pdpl, "flags": sorted(flags), "ndmo": ndmo, "identifier": ident,
            "domain": t["domain"]}


def build_rows():
    cands, labs = load_candidates(), load_labels()
    if len(cands) != len(labs):
        sys.exit(f"{len(cands)} candidates but {len(labs)} labels")
    allcols = [json.loads(l) for l in (GOLD.parent / "public" / "processed" / "columns.jsonl").read_text(
        encoding="utf-8").splitlines()]
    siblings = defaultdict(list)
    for c in allcols:
        siblings[(c["source_dataset"], c["database"], c["table"])].append(c["column"])
    rows = []
    for c, l in zip(cands, labs):
        col, tkey, conf, ov, why = l[0], l[1], l[2], l[3], "\t".join(l[4:])
        if col != c["column"]:
            sys.exit(f"misaligned label {col!r} vs {c['column']!r} in {c['database']}.{c['table']}")
        if tkey not in TYPES:
            sys.exit(f"unknown type {tkey!r} for {c['database']}.{c['table']}.{col}")
        d = derive(tkey, ov)
        rows.append({
            "id": c["id"], "source_dataset": c["source_dataset"], "database": c["database"],
            "table": c["table"], "column": c["column"], "data_type": c["data_type"],
            "description": c["description"], "value_examples": c["value_examples"], "language": c["language"],
            "table_columns": siblings[(c["source_dataset"], c["database"], c["table"])][:40],
            **d, "rationale": why.strip(), "confidence": CONF[conf],
            "label_source": "assistant_draft", "needs_human_check": True, "license": c["license"],
        })
    return rows


def split_dbs(rows):
    by_db = defaultdict(list)
    for r in rows:
        by_db[r["database"]].append(r)
    dbs = sorted(by_db)
    total = len(rows)
    target = {"train": 0.60, "dev": 0.15, "test": 0.25}
    cats = ["non_personal", "personal", "sensitive"]
    glob_share = {k: sum(1 for r in rows if r["pdpl"] == k) / total for k in cats}
    best, best_score = None, 1e9
    for seed in range(SEED_RANGE):
        rng = random.Random(seed)
        order = dbs[:]
        rng.shuffle(order)
        assign, size = {}, Counter()
        for db in order:  # greedy fill towards the target share, with random tie jitter
            deficits = {s: target[s] - size[s] / total for s in target}
            s = max(deficits, key=lambda k: deficits[k] + rng.random() * 0.02)
            assign[db] = s
            size[s] += len(by_db[db])
        score = sum(abs(size[s] / total - target[s]) for s in target)
        for s in target:  # keep the category mix and the source mix similar across splits
            part = [r for r in rows if assign[r["database"]] == s]
            if not part:
                score += 5
                continue
            for k in cats:
                score += 0.5 * abs(sum(1 for r in part if r["pdpl"] == k) / len(part) - glob_share[k])
        if score < best_score:
            best, best_score = assign, score
    return best


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_readme(rows, assign):
    splits = ["train", "dev", "test"]
    cats = ["non_personal", "personal", "sensitive"]
    domains = [d["key"] for d in TAX["domains"]]
    L = ["# Public gold set v1 (assistant draft)", "",
         "Labelled column-classification set built from public schema metadata (BIRD dev, Spider, Synthea "
         "dictionary). Labels are **assistant drafts** (`label_source: assistant_draft`, `needs_human_check: true`) "
         "and follow `data/taxonomy/classification-taxonomy.json`. See `LABELING.md` for the guideline.", "",
         "Files:", "",
         "- `public_gold_v1.jsonl` - all labelled columns (one JSON object per line)",
         "- `splits.json` - database -> split assignment (split by database; no database appears in two splits)",
         "- `public_gold_v1_test.jsonl` - the frozen test split; hashes in `CHECKSUMS`",
         "- `candidates.jsonl`, `labels/part*.tsv` - sampling output and the hand-written labels (source of truth)",
         "- `scripts/` - `select_sample.py`, `build_gold.py` (regenerates everything here); `tests/` - validator",
         "", "Not covered: Arabic column names (no open Arabic source was reachable; the synthetic generator covers "
         "Arabic) and real data values (metadata only).", ""]
    n_db = {s: len({r["database"] for r in rows if assign[r["database"]] == s}) for s in splits}
    L += ["## Size", "", "| split | databases | columns |", "|---|---|---|"]
    for s in splits:
        L.append(f"| {s} | {n_db[s]} | {sum(1 for r in rows if assign[r['database']] == s)} |")
    L.append(f"| **all** | {sum(n_db.values())} | {len(rows)} |")
    L += ["", "## Split x PDPL category", "", "| split | " + " | ".join(cats) + " | total |",
          "|---|" + "---|" * (len(cats) + 1)]
    for s in splits:
        part = [r for r in rows if assign[r["database"]] == s]
        L.append(f"| {s} | " + " | ".join(str(sum(1 for r in part if r["pdpl"] == k)) for k in cats)
                 + f" | {len(part)} |")
    L += ["", "## Split x domain", "", "| domain | " + " | ".join(splits) + " | total |", "|---|---|---|---|---|"]
    for d in domains:
        cnt = [sum(1 for r in rows if r["domain"] == d and assign[r["database"]] == s) for s in splits]
        if sum(cnt):
            L.append(f"| {d} | " + " | ".join(map(str, cnt)) + f" | {sum(cnt)} |")
    L += ["", "## Split x PDPL category x domain", "",
          "| split | pdpl | " + " | ".join(d for d in domains if any(r["domain"] == d for r in rows)) + " |",
          "|---|---|" + "---|" * len([d for d in domains if any(r["domain"] == d for r in rows)])]
    for s in splits:
        for k in cats:
            part = [r for r in rows if assign[r["database"]] == s and r["pdpl"] == k]
            L.append(f"| {s} | {k} | " + " | ".join(
                str(sum(1 for r in part if r["domain"] == d)) for d in domains
                if any(r["domain"] == d for r in rows)) + " |")
    L += ["", "## Split x source dataset", "", "| source | " + " | ".join(splits) + " |", "|---|---|---|---|"]
    for src in sorted({r["source_dataset"] for r in rows}):
        L.append(f"| {src} | " + " | ".join(str(sum(1 for r in rows if r["source_dataset"] == src
                                                     and assign[r["database"]] == s)) for s in splits) + " |")
    L += ["", "## Confidence", "", "| confidence | columns |", "|---|---|"]
    for k, v in Counter(r["confidence"] for r in rows).most_common():
        L.append(f"| {k} | {v} |")
    L += ["", "## Databases per split", ""]
    for s in splits:
        L.append(f"- **{s}**: " + ", ".join(sorted(d for d in assign if assign[d] == s)))
    (GOLD / "README.md").write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")


def main():
    rows = build_rows()
    assign = split_dbs(rows)
    with (GOLD / "public_gold_v1.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            r["split"] = assign[r["database"]]
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with (GOLD / "public_gold_v1_test.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            if r["split"] == "test":
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    splits = {"seed_search": f"greedy by database, best of {SEED_RANGE} seeds", "databases": dict(sorted(assign.items())),
              "counts": {s: {"databases": sum(1 for v in assign.values() if v == s),
                             "columns": sum(1 for r in rows if r["split"] == s)} for s in ("train", "dev", "test")}}
    (GOLD / "splits.json").write_text(json.dumps(splits, indent=2) + "\n", encoding="utf-8", newline="\n")
    write_readme(rows, assign)
    with (GOLD / "CHECKSUMS").open("w", encoding="utf-8", newline="\n") as f:
        for name in ("public_gold_v1_test.jsonl", "splits.json", "public_gold_v1.jsonl"):
            f.write(f"{sha(GOLD / name)}  {name}\n")
    print("rows", len(rows), "splits", splits["counts"])
    for s in ("train", "dev", "test"):
        print(s, Counter(r["pdpl"] for r in rows if r["split"] == s))


if __name__ == "__main__":
    main()
