"""Build every synthetic database into an output folder."""

from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path

from . import __version__
from .companies import COMPANIES
from .database import Database, sha256_file, write_json
from .gen import AS_OF

SPLIT_NOTES = (
    "Split is by DATABASE, never by column, so a model is always evaluated on companies, sectors and naming "
    "conventions it has not seen. rawabi_retail is also the live demo database: classifier numbers measured on it "
    "are in-distribution; report held-out accuracy on the 'test' databases only."
)


def build_all(seed: int, out: Path, *, scale: float = 1.0, only: list[str] | None = None, quiet: bool = False) -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    mods = [m for m in COMPANIES if not only or m.META.name in only]
    if only:
        unknown = set(only) - {m.META.name for m in COMPANIES}
        if unknown:
            raise SystemExit(f"unknown database(s): {', '.join(sorted(unknown))}")
    # remove stale outputs so the folder only ever holds one coherent build
    for m in mods:
        shutil.rmtree(out / m.META.name, ignore_errors=True)
    csv_dir = out / "csv"
    if any(m.META.name == "rawabi_retail" for m in mods):
        shutil.rmtree(csv_dir, ignore_errors=True)

    manifests = []
    csv_labels: list[dict] = []
    for m in mods:
        t0 = time.perf_counter()
        db = Database(m.META, seed=seed, scale=scale, out_dir=out)
        m.build(db)
        man = db.finish()
        manifests.append(man)
        for fname, table in db.csv_files:
            for c in table.cols:
                lab = c.label()
                csv_labels.append(
                    {
                        "file": fname,
                        "source_table": table.fq,
                        "column": c.name,
                        "type": c.type,
                        "pdpl": lab["pdpl"],
                        "flags": lab["flags"],
                        "ndmo": lab["ndmo"],
                        "identifier": lab["identifier"],
                        "domain": lab["domain"],
                        "meaning_en": c.en,
                        "meaning_ar": c.ar,
                        "naming_style": c.style,
                    }
                )
        if not quiet:
            rows = sum(t["rows"] for t in man["tables"])
            cols = sum(t["columns"] for t in man["tables"])
            print(
                f"  {m.META.name:<18} {len(man['tables']):>3} tables {cols:>4} columns {rows:>9,} rows "
                f"({time.perf_counter() - t0:5.1f}s)"
            )
    if csv_labels:
        write_json(csv_dir / "labels.json", {"database": "rawabi_retail", "columns": csv_labels})

    splits = {
        "train": [m.META.name for m in COMPANIES if m.META.split == "train"],
        "test": [m.META.name for m in COMPANIES if m.META.split == "test"],
        "demo_database": "rawabi_retail",
        "notes": SPLIT_NOTES,
    }
    write_json(out / "splits.json", splits)

    csv_files = sorted(csv_dir.glob("*")) if csv_dir.exists() else []
    csv_entries = [{"path": f"csv/{p.name}", "sha256": sha256_file(p)} for p in csv_files]
    all_dbs = []
    for m in COMPANIES:
        mp = out / m.META.name / "manifest.json"
        if mp.exists():
            import json

            all_dbs.append(json.loads(mp.read_text(encoding="utf-8")))
    content = hashlib.sha256(
        "".join(x["database"] + x["content_sha256"] for x in all_dbs).encode()
        + "".join(e["path"] + e["sha256"] for e in csv_entries).encode()
    ).hexdigest()
    top = {
        "generator": "mizan_synth",
        "generator_version": __version__,
        "seed": seed,
        "scale": scale,
        "as_of": AS_OF.isoformat(),
        "fictional": True,
        "content_sha256": content,
        "databases": [
            {
                "database": x["database"],
                "split": x["split"],
                "content_sha256": x["content_sha256"],
                "tables": len(x["tables"]),
                "columns": sum(t["columns"] for t in x["tables"]),
                "rows": sum(t["rows"] for t in x["tables"]),
            }
            for x in all_dbs
        ],
        "csv": csv_entries,
    }
    write_json(out / "manifest.json", top)
    return top
