"""Download UCI Machine Learning Repository metadata and tables (Phase 8, real public data).

    cd backend
    uv run python -I ../data/public/scripts/real/fetch_uci.py [--max 160]

Source: https://archive.ics.uci.edu (licence: CC BY 4.0, the repository's statement for its
datasets). The API gives each dataset's variables with role, type, demographic tag and
description; tabular datasets with a `data_url` are downloaded (at most 8 MB each, at most
2,000 rows kept). Raw files go to $MIZAN_PUBLIC_RAW/uci, outside the repository. Files are
data only and are never executed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import httpx

API = "https://archive.ics.uci.edu/api"
UA = {"User-Agent": "Mozilla/5.0 (research data client; column-metadata study)"}
RAW = Path(os.environ.get("MIZAN_PUBLIC_RAW", "S:/mizan-ft-cache/public-raw")) / "uci"
MAX_BYTES = 8 * 1024 * 1024
MAX_LINES = 2001
SKIP_WORDS = ("image", "time-series", "sequential", "text", "spatiotemporal")


def metadata(client: httpx.Client) -> list[dict]:
    path = RAW / "metadata.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    listing = client.get(f"{API}/datasets/list").json()["data"]
    out = []
    for i, item in enumerate(listing):
        r = client.get(f"{API}/dataset", params={"id": item["id"]})
        if r.status_code == 200 and r.json().get("data"):
            out.append(r.json()["data"])
        time.sleep(0.1)
        if (i + 1) % 100 == 0:
            print(f"  metadata {i + 1} / {len(listing)}", flush=True)
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def eligible(d: dict) -> bool:
    chars = str(d.get("characteristics") or "").lower()
    if not d.get("data_url") or any(w in chars for w in SKIP_WORDS):
        return False
    variables = d.get("variables") or []
    return 3 <= len(variables) <= 400 and (d.get("num_instances") or 0) >= 20


def download(client: httpx.Client, url: str, dest: Path) -> bool:
    """Stream at most MAX_BYTES and keep the first MAX_LINES lines (header + 2,000 rows)."""
    data = bytearray()
    with client.stream("GET", url) as r:
        if r.status_code != 200:
            return False
        for chunk in r.iter_bytes():
            data += chunk
            if len(data) > MAX_BYTES or data.count(b"\n") > MAX_LINES:
                break
    lines = bytes(data).split(b"\n")[:MAX_LINES]
    if len(lines) < 3:
        return False
    dest.write_bytes(b"\n".join(lines[:-1]) + b"\n")  # drop a possibly truncated last line
    return True


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser()
    parser.add_argument("--max", type=int, default=160)
    args = parser.parse_args()
    (RAW / "csv").mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers=UA, timeout=120, follow_redirects=True) as client:
        datasets = [d for d in metadata(client) if eligible(d)]
        # Diverse areas: round-robin over the repository's subject areas, by id within each.
        by_area: dict[str, list[dict]] = {}
        for d in sorted(datasets, key=lambda d: d["uci_id"]):
            by_area.setdefault(str(d.get("area") or "Other"), []).append(d)
        order: list[dict] = []
        while any(by_area.values()):
            for area in sorted(by_area):
                if by_area[area]:
                    order.append(by_area[area].pop(0))
        print(f"eligible: {len(datasets)}; areas: {sorted(by_area)}")
        manifest = []
        for d in order:
            if len(manifest) >= args.max:
                break
            dest = RAW / "csv" / f"{d['uci_id']}.csv"
            if not dest.is_file() and not download(client, d["data_url"], dest):
                print(f"  skip {d['uci_id']} {d['name']}")
                continue
            manifest.append(
                {
                    "uci_id": d["uci_id"],
                    "name": d["name"],
                    "area": d.get("area"),
                    "file": f"csv/{d['uci_id']}.csv",
                    "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
                    "bytes": dest.stat().st_size,
                }
            )
            time.sleep(0.1)
        (RAW / "manifest.json").write_text(
            json.dumps(
                {
                    "source": "uci",
                    "url": "https://archive.ics.uci.edu",
                    "licence": "CC BY 4.0",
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
