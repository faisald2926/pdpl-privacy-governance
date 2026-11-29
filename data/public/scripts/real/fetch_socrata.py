"""Download US open-government tables from Socrata portals (Phase 8, real public data).

    cd backend
    uv run python -I ../data/public/scripts/real/fetch_socrata.py [--max 170]

Source: the Socrata Discovery API (api.us.socrata.com), which indexes the open-data portals of
US cities, counties, states and federal agencies (the portals data.gov federates). Only
datasets whose licence metadata is public domain or an open licence that allows reuse and
redistribution are kept (KEEP_LICENCES). For each chosen dataset the first 2,000 rows are read
through the SODA API as CSV (`/resource/<id>.csv`, API field names as headers). Raw files go
to $MIZAN_PUBLIC_RAW/us_socrata, outside the repository; they are data only, never executed.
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

CATALOG = "https://api.us.socrata.com/api/catalog/v1"
UA = {"User-Agent": "Mozilla/5.0 (research data client; column-metadata study)"}
RAW = Path(os.environ.get("MIZAN_PUBLIC_RAW", "S:/mizan-ft-cache/public-raw")) / "us_socrata"
ROWS = 2000
KEEP_LICENCES = {
    "Public Domain",
    "Public Domain U.S. Government",
    "Creative Commons 1.0 Universal (Public Domain Dedication)",
    "Open Data Commons Public Domain Dedication and License",
    "Creative Commons Attribution 4.0 International",
    "Creative Commons Attribution 3.0 Unported",
    "Open Data Commons Attribution License",
    "Creative Commons Attribution | Share Alike 4.0 International",
    "Open Data Commons Open Database License",
}
# Topics chosen to cover tables about people (staff, licences, cases, patients, students) and
# tables about things (budgets, assets, inspections, measurements).
QUERIES = (
    "employee",
    "salary",
    "payroll",
    "license",
    "permit",
    "inspection",
    "arrest",
    "inmate",
    "patient",
    "hospital",
    "student",
    "school",
    "voter",
    "contract",
    "vendor",
    "crash",
    "complaint",
    "budget",
    "spending",
    "grant",
    "property",
    "business",
    "restaurant",
    "election",
    "vaccination",
    "death",
    "court",
    "lobbyist",
    "contribution",
    "applicant",
    "volunteer",
    "member",
    "claims",
    "benefit",
    "housing",
    "water quality",
    "traffic count",
    "library",
    "fleet",
    "energy",
)
PER_DOMAIN = 6


def search(client: httpx.Client, q: str) -> list[dict]:
    r = client.get(CATALOG, params={"q": q, "only": "dataset", "limit": 100})
    r.raise_for_status()
    return r.json()["results"]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser()
    parser.add_argument("--max", type=int, default=170)
    args = parser.parse_args()
    (RAW / "csv").mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers=UA, timeout=120, follow_redirects=True) as client:
        cat_path = RAW / "catalog.json"
        if cat_path.is_file():
            found = json.loads(cat_path.read_text(encoding="utf-8"))
        else:
            found = {}
            for q in QUERIES:
                for item in search(client, q):
                    rid = item["resource"]["id"]
                    found.setdefault(rid, {**item, "query": q})
                time.sleep(0.3)
            cat_path.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
        candidates = [
            x
            for x in found.values()
            if x["metadata"].get("license") in KEEP_LICENCES
            and len(x["resource"].get("columns_field_name") or []) >= 3
        ]
        candidates.sort(key=lambda x: (x["query"], x["resource"]["id"]))
        print(f"catalogue hits: {len(found)}; licensed: {len(candidates)}")
        per_domain: dict[str, int] = {}
        per_query: dict[str, int] = {}
        manifest = []
        for x in candidates:
            if len(manifest) >= args.max:
                break
            domain = x["metadata"]["domain"]
            if per_domain.get(domain, 0) >= PER_DOMAIN or per_query.get(x["query"], 0) >= 7:
                continue
            rid = x["resource"]["id"]
            dest = RAW / "csv" / f"{rid}.csv"
            if not dest.is_file():
                try:
                    r = client.get(f"https://{domain}/resource/{rid}.csv", params={"$limit": ROWS})
                except httpx.HTTPError as exc:
                    print(f"  skip {domain}/{rid}: {type(exc).__name__}")
                    continue
                if r.status_code != 200 or r.content.count(b"\n") < 3:
                    print(f"  skip {domain}/{rid}: HTTP {r.status_code}")
                    continue
                dest.write_bytes(r.content)
                time.sleep(0.2)
            per_domain[domain] = per_domain.get(domain, 0) + 1
            per_query[x["query"]] = per_query.get(x["query"], 0) + 1
            manifest.append(
                {
                    "id": rid,
                    "domain": domain,
                    "name": x["resource"]["name"],
                    "licence": x["metadata"]["license"],
                    "query": x["query"],
                    "file": f"csv/{rid}.csv",
                    "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
                    "bytes": dest.stat().st_size,
                }
            )
        (RAW / "manifest.json").write_text(
            json.dumps(
                {
                    "source": "us_socrata",
                    "url": "https://api.us.socrata.com/api/catalog/v1",
                    "licence": "per dataset (public domain or open licence; see files[].licence)",
                    "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "files": manifest,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"done: {len(manifest)} files from {len(per_domain)} portals")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
