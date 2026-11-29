"""Profile the downloaded real public tables exactly as Discovery does, split them, and write the
committed metadata plus the local caches (Phase 8).

    cd backend
    uv run python -I ../data/public/scripts/real/build_columns.py

Every raw CSV (from fetch_qatar.py, fetch_uci.py, fetch_socrata.py) goes through Discovery's
own file connector and profiler (`FileConnector` -> `build_profiles`), the path an uploaded CSV
takes in the product, so names are sanitised and types inferred the same way. Per table at
most `MAX_LABELLED` columns are chosen for labelling; every column stays as context.

Committed (no raw values):
- data/public/real/tables.jsonl   one row per table: source, dataset, title, publisher,
                                  licence, URL, split group, columns, raw-file sha256
- data/public/real/columns.jsonl  one row per labelled column: name, original header, comment,
                                  inferred type, null and distinct ratios and the prompt digest
                                  (value shapes, shape-masked samples or tagged excerpts:
                                  exactly what Discovery shows a model)
- data/public/real/splits.json    split group -> split
Local only (raw values, gitignored or outside the repo):
- ml/eval/.cache/public_real/profiles.json   the profiles with their sampled raw values (rules
                                             need them: checksums, patterns)
- $MIZAN_PUBLIC_RAW/annotate/*.tsv            annotation sheets

Splits are by source group, never by column: Qatar by publisher, UCI by dataset, US portals by
portal (city, county or agency). A seeded search picks the assignment whose test split is
closest to the targets (TEST_TARGETS) with at least 30% Arabic columns.
"""

from __future__ import annotations

import dataclasses
import hashlib
import html
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
for _p in (REPO / "backend",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.core.ai.masking import mask_value  # noqa: E402
from app.modules.discovery.ai.hybrid import column_input, is_given_name  # noqa: E402
from app.modules.discovery.ai.prompt import column_digest  # noqa: E402
from app.modules.discovery.classification import (  # noqa: E402
    ClassificationContext,
    ColumnProfile,
    classify_columns,
)
from app.modules.discovery.classification.datatypes import TableInfo  # noqa: E402
from app.modules.discovery.connectors.files import FileConnector, _table_name  # noqa: E402
from app.modules.discovery.profiling import build_profiles  # noqa: E402

RAW = Path(os.environ.get("MIZAN_PUBLIC_RAW", "S:/mizan-ft-cache/public-raw"))
OUT = REPO / "data" / "public" / "real"
CACHE = REPO / "ml" / "eval" / ".cache" / "public_real"
MAX_LABELLED = 20
# Per source: at most this many tables (round-robin over publishers, in download order) and
# labelled columns per table, so that no source or table dominates.
SOURCE_CAPS = {"qatar_od": (260, 10), "uci": (150, 12), "us_socrata": (170, 14)}
AR = re.compile(r"[\u0600-\u06FF]")
TAG = re.compile(r"<[^>]+>")
# Test and dev targets in labelled columns per source (the rest is train). Qatar carries the
# Arabic headers, so it takes the largest share of the test split (>= 30% Arabic overall).
TEST_TARGETS = {"qatar_od": 250, "uci": 75, "us_socrata": 85}
DEV_TARGETS = {"qatar_od": 200, "uci": 80, "us_socrata": 90}
SEED_SEARCH = 3000
SIMILAR = 0.5  # Qatar tables whose header sets overlap this much (Jaccard) share a split group
CHUNK = 700  # labelled rows per train/dev annotation sheet (whole tables)


def clip(text: str | None, n: int = 160) -> str | None:
    if not text:
        return None
    flat = " ".join(html.unescape(TAG.sub(" ", str(text))).split())
    if not flat or flat.lower() in ("n/a", "none", "null", "-"):
        return None
    return flat if len(flat) <= n else flat[: n - 1].rstrip() + "…"


def slug(text: str, limit: int = 48) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = ""
    for w in words:
        nxt = f"{out}_{w}" if out else w
        if len(nxt) > limit:
            break
        out = nxt
    return out or "table"


# ------------------------------------------------------------------ sources
def qatar() -> list[dict[str, Any]]:
    base = RAW / "qatar_od"
    catalog = {d["dataset_id"]: d for d in json.loads((base / "catalog.json").read_text("utf-8"))}
    manifest = json.loads((base / "manifest.json").read_text("utf-8"))
    out = []
    for f in manifest["files"]:
        d = catalog[f["dataset_id"]]
        m = d["metas"]["default"]
        comments = {
            (fl.get("label") or fl.get("name")): clip(fl.get("description"))
            for fl in d.get("fields") or []
        }
        out.append(
            {
                "source": "qatar_od",
                "dataset_id": d["dataset_id"],
                "name": d["dataset_id"].replace("-", " "),
                "title": clip(m.get("title"), 200),
                "description": clip(m.get("description"), 300),
                "publisher": m.get("publisher") or "",
                "group": f"qatar_od:{m.get('publisher') or 'unknown'}",
                "licence": "CC BY 4.0",
                "url": f"https://www.data.gov.qa/explore/dataset/{d['dataset_id']}/",
                "path": base / f["file"],
                "sha256": f["sha256"],
                "comments": comments,
            }
        )
    return out


def uci() -> list[dict[str, Any]]:
    base = RAW / "uci"
    meta = {d["uci_id"]: d for d in json.loads((base / "metadata.json").read_text("utf-8"))}
    manifest = json.loads((base / "manifest.json").read_text("utf-8"))
    out = []
    for f in manifest["files"]:
        d = meta[f["uci_id"]]
        comments = {}
        for v in d.get("variables") or []:
            desc = clip(v.get("description"))
            if desc and v.get("units"):
                desc = clip(f"{desc} ({v['units']})")
            comments[v["name"]] = desc
        out.append(
            {
                "source": "uci",
                "dataset_id": str(d["uci_id"]),
                "name": d["name"],
                "title": clip(d["name"], 200),
                "description": clip(d.get("abstract"), 300),
                "publisher": f"UCI ML Repository ({d.get('area') or 'other'})",
                "group": f"uci:{d['uci_id']}",
                "licence": "CC BY 4.0",
                "url": d.get("repository_url") or "https://archive.ics.uci.edu",
                "path": base / f["file"],
                "sha256": f["sha256"],
                "comments": comments,
            }
        )
    return out


def socrata() -> list[dict[str, Any]]:
    base = RAW / "us_socrata"
    catalog = json.loads((base / "catalog.json").read_text("utf-8"))
    manifest = json.loads((base / "manifest.json").read_text("utf-8"))
    out = []
    for f in manifest["files"]:
        x = catalog[f["id"]]
        r = x["resource"]
        comments = {
            name: clip(desc)
            for name, desc in zip(
                r.get("columns_field_name") or [], r.get("columns_description") or [], strict=False
            )
        }
        out.append(
            {
                "source": "us_socrata",
                "dataset_id": f["id"],
                "name": r["name"],
                "title": clip(r["name"], 200),
                "description": clip(r.get("description"), 300),
                "publisher": f["domain"],
                "group": f"us_socrata:{f['domain']}",
                "licence": f["licence"],
                "url": f"https://{f['domain']}/d/{f['id']}",
                "path": base / f["file"],
                "sha256": f["sha256"],
                "comments": comments,
            }
        )
    return out


# ------------------------------------------------------------------ profiling
def profile(entry: dict[str, Any], table: str) -> tuple[list[ColumnProfile], dict[str, str]]:
    """Discovery's own CSV path; returns the profiles and sanitised name -> original header."""
    data = entry["path"].read_bytes()
    with FileConnector(data, f"{table}.csv", sample_size=500) as conn:
        parsed = conn.tables()
        snapshot = conn.snapshot()
    header = parsed[0][1][0] if parsed and parsed[0][1] else []
    used: set[str] = set()
    names = {_table_name(h or f"column_{i + 1}", used): h for i, h in enumerate(header)}
    profiles = build_profiles(snapshot)
    out = []
    for p in profiles:
        original = names.get(p.column, p.column)
        comment = entry["comments"].get(original)
        out.append(dataclasses.replace(p, comment=comment))
    return out, names


def examples(p: ColumnProfile) -> list[str]:
    """Category values for annotators (local sheets only): only for columns with few distinct
    values, short and with nothing that looks like an identifier."""
    values = [v for v in p.values if v]
    counts = Counter(values)
    if not counts or len(counts) > 12:
        return []
    out = []
    for v, _ in counts.most_common(6):
        if len(v) > 30 or "@" in v or re.search(r"\d{6,}", v):
            continue
        out.append(v)
    return out


def choose_labelled(
    profiles: list[ColumnProfile], table: str, limit: int = MAX_LABELLED, latin: int | None = None
) -> list[ColumnProfile]:
    """Up to `limit` columns with values; Arabic headers first (the scarce resource), then a
    deterministic pseudo-random choice, with at most `latin` non-Arabic headers if given."""
    usable = [
        p
        for p in profiles
        if not p.column.startswith((":@", "_")) and p.values and (p.null_rate or 0) < 1.0
    ]
    if latin is not None:
        arabic = [p for p in usable if AR.search(p.column)]
        other = sorted(
            (p for p in usable if not AR.search(p.column)),
            key=lambda p: hashlib.sha1(f"{table}|{p.column}".encode()).hexdigest(),
        )[:latin]
        usable = [p for p in usable if p in arabic or p in other]
    if len(usable) <= limit:
        return usable
    ranked = sorted(
        usable,
        key=lambda p: (
            not AR.search(p.column),
            hashlib.sha1(f"{table}|{p.column}".encode()).hexdigest(),
        ),
    )[:limit]
    keep = {p.key for p in ranked}
    return [p for p in usable if p.key in keep]


# ------------------------------------------------------------------ split
def assign(groups: dict[str, Counter[str]]) -> tuple[dict[str, str], int]:
    """group -> split. Seeded shuffles; the assignment closest to the targets wins."""
    by_source: dict[str, list[str]] = defaultdict(list)
    for g in sorted(groups):
        by_source[g.split(":", 1)[0]].append(g)
    best: tuple[float, int, dict[str, str]] | None = None
    for seed in range(SEED_SEARCH):
        rng = random.Random(seed)  # noqa: S311 - reproducible split, not security
        split: dict[str, str] = {}
        cost = 0.0
        test_total = test_ar = 0
        for source, names in by_source.items():
            order = list(names)
            rng.shuffle(order)
            t = d = 0
            for g in order:
                n = sum(groups[g].values())
                if t < TEST_TARGETS[source] and t + n <= TEST_TARGETS[source] * 1.25:
                    split[g] = "test"
                    t += n
                    test_total += n
                    test_ar += groups[g]["ar"]
                elif d < DEV_TARGETS[source] and d + n <= DEV_TARGETS[source] * 1.25:
                    split[g] = "dev"
                    d += n
                else:
                    split[g] = "train"
            cost += abs(t - TEST_TARGETS[source]) + 0.5 * abs(d - DEV_TARGETS[source])
        if test_total < 300 or test_ar < 0.3 * test_total:
            continue
        if best is None or cost < best[0]:
            best = (cost, seed, split)
    if best is None:
        raise SystemExit("no split meets: test >= 300 columns and >= 30% Arabic")
    return best[2], best[1]


def capped(entries: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Round-robin over publishers in download order, up to `limit` tables."""
    queues: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in entries:
        queues[e["publisher"]].append(e)
    out: list[dict[str, Any]] = []
    while len(out) < limit and any(queues.values()):
        for publisher in list(queues):
            if queues[publisher] and len(out) < limit:
                out.append(queues[publisher].pop(0))
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    entries = [
        e
        for source, items in (("qatar_od", qatar()), ("uci", uci()), ("us_socrata", socrata()))
        for e in capped(items, SOURCE_CAPS[source][0])
    ]
    used_tables: set[str] = set()
    tables: list[dict[str, Any]] = []
    all_profiles: dict[str, list[ColumnProfile]] = {}
    labelled: dict[str, list[ColumnProfile]] = {}
    headers: dict[str, dict[str, str]] = {}
    for entry in entries:
        base = slug(entry["name"])
        table, n = base, 2
        while table in used_tables:
            table, n = f"{base}_{n}", n + 1
        used_tables.add(table)
        try:
            profiles, names = profile(entry, table)
        except Exception as exc:  # noqa: BLE001 - a broken file is skipped, not fatal
            print(f"skip {entry['source']}:{entry['dataset_id']}: {type(exc).__name__}")
            continue
        chosen = choose_labelled(
            profiles,
            table,
            SOURCE_CAPS[entry["source"]][1],
            latin=3 if entry["source"] == "qatar_od" else None,
        )
        if len(profiles) < 2 or not chosen:
            continue
        all_profiles[table] = profiles
        labelled[table] = chosen
        headers[table] = names
        tables.append(
            {
                "table": table,
                **{k: entry[k] for k in ("source", "dataset_id", "title", "description")},
                **{k: entry[k] for k in ("publisher", "group", "licence", "url")},
                "rows": profiles[0].row_count,
                "columns": [p.column for p in profiles],
                "labelled": [p.column for p in chosen],
                "raw_sha256": entry["sha256"],
            }
        )
    # Qatar: one publisher holds most tables, so a publisher cannot be the split unit. Tables
    # are grouped instead by overlapping header sets (union-find, Jaccard >= SIMILAR), so a
    # table and its near-copies (another year, one more breakdown) share a split.
    qa = [t for t in tables if t["source"] == "qatar_od"]
    norm = {
        t["table"]: {re.sub(r"[\d_]+", " ", c).strip().lower() for c in t["columns"]} for t in qa
    }
    parent = {t["table"]: t["table"] for t in qa}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(qa):
        for b in qa[i + 1 :]:
            sa, sb = norm[a["table"]], norm[b["table"]]
            if sa and sb and len(sa & sb) / len(sa | sb) >= SIMILAR:
                parent[find(a["table"])] = find(b["table"])
    for t in qa:
        t["group"] = f"qatar_od:{find(t['table'])}"
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for t in tables:
        for c in t["labelled"]:
            groups[t["group"]]["ar" if AR.search(c) else "en"] += 1
    for source in SOURCE_CAPS:
        sizes = sorted(
            (sum(c.values()), c["ar"]) for g, c in groups.items() if g.startswith(source)
        )
        print(
            f"{source}: {len(sizes)} groups; largest {sizes[-5:]}; arabic {sum(a for _, a in sizes)}"
            f" of {sum(n for n, _ in sizes)}"
        )
    split, seed = assign(groups)
    for t in tables:
        t["split"] = split[t["group"]]

    columns: list[dict[str, Any]] = []
    sheets: dict[str, list[str]] = defaultdict(list)
    info = {t["table"]: t for t in tables}
    context = ClassificationContext(
        tables={t["table"]: TableInfo(comment=t["title"], row_count=t["rows"]) for t in tables}
    )
    for table, profiles in all_profiles.items():
        t = info[table]
        decisions = {d.key: d for d in classify_columns(profiles, context)}
        for p in labelled[table]:
            digest = column_digest(column_input(p), is_name=is_given_name)
            digest.pop("name", None)
            committed = dict(digest)
            if "excerpts" in committed:
                # Tagged excerpts keep ordinary words, which in real text may name a person
                # the taggers miss: the committed file keeps shape masks only.
                committed.pop("excerpts")
                masks: list[str] = []
                for v in p.values:
                    m = mask_value(v, max_length=24)
                    if m and m not in masks:
                        masks.append(m)
                    if len(masks) >= 3:
                        break
                committed["masked"] = masks
            cid = "r_" + hashlib.sha1(f"{t['source']}|{table}|{p.column}".encode()).hexdigest()[:12]
            row = {
                "id": cid,
                "source": t["source"],
                "table": table,
                "column": p.column,
                "header": headers[table].get(p.column, p.column),
                "comment": p.comment,
                "data_type": p.data_type,
                "language": "ar" if AR.search(p.column) else "en",
                "null_rate": p.null_rate,
                "distinct_ratio": p.distinct_ratio,
                "digest": committed,
                "split": t["split"],
            }
            columns.append(row)
            d = decisions[p.key]
            shown = digest.get("excerpts") or digest.get("masked") or []
            fields = [
                cid,
                p.column,
                f"comment={(p.comment or '')[:120]}" if p.comment else "",
                p.data_type,
                f"nulls={digest.get('nulls')} distinct={digest.get('distinct')}",
                "shapes=" + "; ".join(digest.get("shapes") or [])[:80],
                ("excerpts=" if digest.get("excerpts") else "masked=") + " / ".join(shown)[:160],
                ("values=" + " / ".join(examples(p))[:120]) if examples(p) else "",
                # Test annotators label blind: no rules pre-label on the test sheet.
                "" if t["split"] == "test" else f"prelabel={d.type_key}/{d.pdpl_category}",
            ]
            line = " | ".join(f.replace("\n", " ") for f in fields if f)
            sheets[t["split"]].append(f"{table}\t{line}")

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "tables.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for t in sorted(tables, key=lambda t: t["table"]):
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")
    with (OUT / "columns.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for c in sorted(columns, key=lambda c: (c["table"], c["column"])):
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    counts: dict[str, Any] = defaultdict(lambda: defaultdict(Counter))
    for c in columns:
        counts[c["split"]][c["source"]][c["language"]] += 1
    (OUT / "splits.json").write_text(
        json.dumps(
            {
                "rule": "split by source group (Qatar: publisher; UCI: dataset; US: portal)",
                "seed": seed,
                "groups": dict(sorted(split.items())),
                "labelled_columns": {
                    s: {k: dict(v) for k, v in d.items()} for s, d in counts.items()
                },
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / "profiles.json").write_text(
        json.dumps(
            {t: [dataclasses.asdict(p) for p in ps] for t, ps in all_profiles.items()},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # Annotation sheets, grouped by table (a header block, then one line per column to label),
    # in chunks of whole tables of about CHUNK rows. Local only (category values are raw).
    sheet_dir = RAW / "annotate"
    sheet_dir.mkdir(parents=True, exist_ok=True)
    for name, lines in sheets.items():
        by_table: dict[str, list[str]] = defaultdict(list)
        for line in lines:
            tname, _, rest = line.partition("\t")
            by_table[tname].append(rest)
        order = sorted(by_table, key=lambda k: hashlib.sha1(k.encode()).hexdigest())
        chunks: list[list[str]] = [[]]
        count = 0
        limit = 10_000 if name == "test" else CHUNK
        for tname in order:
            if count >= limit:
                chunks.append([])
                count = 0
            t = info[tname]
            chunks[-1].append(
                f"\n## table {tname} | source {t['source']} | rows {t['rows']}\n"
                f"title: {t['title']}\npublisher: {t['publisher']}\n"
                f"description: {(t['description'] or '')[:220]}\n"
                f"all columns: {', '.join(t['columns'])[:600]}"
            )
            chunks[-1].extend(by_table[tname])
            count += len(by_table[tname])
        for i, chunk in enumerate(chunks, start=1):
            (sheet_dir / f"{name}_{i:02d}.txt").write_text("\n".join(chunk) + "\n", "utf-8")
    print(json.dumps({s: {k: dict(v) for k, v in d.items()} for s, d in counts.items()}, indent=1))
    print(f"tables {len(tables)}, labelled columns {len(columns)}, split seed {seed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
