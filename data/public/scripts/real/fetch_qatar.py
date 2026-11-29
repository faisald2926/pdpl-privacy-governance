"""Download the Qatar Open Data Portal catalogue and CSV exports (Phase 8, real public data).

    cd backend
    uv run python -I ../data/public/scripts/real/fetch_qatar.py [--max 700]

Source: https://www.data.gov.qa (Opendatasoft). Every dataset carries its licence in its
metadata; only datasets whose licence is "CC BY" (Creative Commons Attribution 4.0) are kept.
Raw files go to $MIZAN_PUBLIC_RAW/qatar_od (default S:/mizan-ft-cache/public-raw/qatar_od),
outside the repository: catalog.json plus one CSV per dataset (headers are the portal's field
labels, often Arabic). Files are data only and are never executed.

Near-duplicates (the same table published once per year) are collapsed before downloading:
one dataset per (publisher, sorted field labels) signature, the one with the most records.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

BASE = "https://www.data.gov.qa/api/explore/v2.1"
UA = {"User-Agent": "Mozilla/5.0 (research data client; column-metadata study)"}
RAW = Path(os.environ.get("MIZAN_PUBLIC_RAW", "S:/mizan-ft-cache/public-raw")) / "qatar_od"
KEEP_LICENCES = {"CC BY"}
MAX_ROWS = 2000
AR = re.compile(r"[\u0600-\u06FF]")


def catalog(client: httpx.Client) -> list[dict]:
    out: list[dict] = []
    offset = 0
    while True:
        r = client.get(f"{BASE}/catalog/datasets", params={"limit": 100, "offset": offset})
        r.raise_for_status()
        page = r.json()
        out += page["results"]
        offset += 100
        if offset >= page["total_count"] or not page["results"]:
            return out
        time.sleep(0.2)


def signature(d: dict) -> str:
    m = d["metas"]["default"]
    labels = sorted((f.get("label") or f.get("name") or "").strip().lower() for f in d["fields"])
    raw = json.dumps([m.get("publisher") or "", labels], ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser()
    parser.add_argument("--max", type=int, default=700, help="datasets to download")
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / "csv").mkdir(exist_ok=True)
    with httpx.Client(headers=UA, timeout=90, follow_redirects=True) as client:
        cat_path = RAW / "catalog.json"
        if cat_path.is_file():
            datasets = json.loads(cat_path.read_text(encoding="utf-8"))
        else:
            datasets = catalog(client)
            cat_path.write_text(json.dumps(datasets, ensure_ascii=False), encoding="utf-8")
        print(f"catalogue: {len(datasets)} datasets")
        best: dict[str, dict] = {}
        for d in datasets:
            m = d["metas"]["default"]
            if m.get("license") not in KEEP_LICENCES or len(d.get("fields") or []) < 2:
                continue
            if (m.get("records_count") or 0) < 3:
                continue
            key = signature(d)
            if key not in best or (m.get("records_count") or 0) > (
                best[key]["metas"]["default"].get("records_count") or 0
            ):
                best[key] = d
        chosen = sorted(best.values(), key=lambda d: d["dataset_id"])
        # Arabic headers first (the scarce resource), then the rest; deterministic order.
        chosen.sort(key=lambda d: not any(AR.search(f.get("label") or "") for f in d["fields"]))
        chosen = chosen[: args.max]
        print(f"unique signatures: {len(best)}; downloading {len(chosen)}")
        manifest = []
        for i, d in enumerate(chosen):
            ds = d["dataset_id"]
            path = RAW / "csv" / f"{ds}.csv"
            if not path.is_file():
                r = client.get(
                    f"{BASE}/catalog/datasets/{ds}/exports/csv",
                    params={"delimiter": ",", "use_labels": "true", "limit": MAX_ROWS},
                )
                if r.status_code != 200:
                    print(f"  skip {ds}: HTTP {r.status_code}")
                    continue
                path.write_bytes(r.content)
                time.sleep(0.15)
            manifest.append(
                {
                    "dataset_id": ds,
                    "file": f"csv/{ds}.csv",
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "bytes": path.stat().st_size,
                }
            )
            if (i + 1) % 50 == 0:
                print(f"  {i + 1} / {len(chosen)}", flush=True)
        (RAW / "manifest.json").write_text(
            json.dumps(
                {
                    "source": "qatar_od",
                    "url": "https://www.data.gov.qa",
                    "licence": "CC BY 4.0 (per-dataset metadata: 'CC BY')",
                    "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "files": manifest,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"done: {len(manifest)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
