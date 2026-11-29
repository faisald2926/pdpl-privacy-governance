"""Download public source data into data/public/raw/<dataset>/ and write sources.json.

Only column-level metadata is fetched (no database rows, no personal data):
  - BIRD dev: only dev_databases/*/database_description/*.csv, pulled from the
    official 346 MB archive with HTTP range requests (the SQLite files are skipped).
  - Spider: tables.json from the official GitHub repo.
  - Synthea: CSV data dictionary (GitHub wiki).
  - gretelai/synthetic_pii_finance_multilingual: English train split (Hugging Face).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import shutil
import sys
import zipfile
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
SOURCES = ROOT / "sources.json"
UA = {"User-Agent": "mizan-public-data/0.1 (research download)"}

BIRD_URL = "https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip"
SPIDER_URL = "https://raw.githubusercontent.com/taoyds/spider/master/evaluation_examples/examples/tables.json"
SYNTHEA_URL = "https://raw.githubusercontent.com/wiki/synthetichealth/synthea/CSV-File-Data-Dictionary.md"
GRETEL_URL = ("https://huggingface.co/datasets/gretelai/synthetic_pii_finance_multilingual/"
              "resolve/main/data/English_train-00000-of-00001.parquet")


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, headers=UA, stream=True, timeout=120) as r:
        r.raise_for_status()
        with dest.open("wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)


class RangeFile(io.RawIOBase):
    """Seekable read-only file over HTTP range requests (used to list/extract zip members)."""

    def __init__(self, url: str):
        self.url = url
        head = requests.head(url, headers=UA, allow_redirects=True, timeout=60)
        head.raise_for_status()
        self.size = int(head.headers["Content-Length"])
        self.etag = head.headers.get("ETag", "")
        self.pos = 0
        self.cache: dict[int, bytes] = {}

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def read(self, n=-1):
        if n < 0 or self.pos + n > self.size:
            n = self.size - self.pos
        if n <= 0:
            return b""
        start, end = self.pos, self.pos + n - 1
        r = requests.get(self.url, headers={**UA, "Range": f"bytes={start}-{end}"}, timeout=120)
        if r.status_code != 206:
            raise RuntimeError(f"server did not honour Range ({r.status_code})")
        self.pos += len(r.content)
        return r.content

    def readinto(self, b):
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)


def get_bird() -> dict:
    """Download the official dev.zip (~346 MB, the nested zip is deflated so ranges cannot be used),
    keep only column-metadata files, then delete the archive (SQLite data is never kept)."""
    out = RAW / "bird_dev"
    out.mkdir(parents=True, exist_ok=True)
    tmp = RAW / "_tmp_bird"
    tmp.mkdir(parents=True, exist_ok=True)
    outer = tmp / "dev.zip"
    if not outer.exists():
        fetch(BIRD_URL, outer)
    archive_sha, archive_size = sha256_file(outer), outer.stat().st_size
    total = n = 0
    with zipfile.ZipFile(outer) as z:
        for name in z.namelist():
            if name.endswith("dev_tables.json"):
                (out / "dev_tables.json").write_bytes(z.read(name))
        inner = tmp / "dev_databases.zip"
        with z.open("dev_20240627/dev_databases.zip") as src, inner.open("wb") as dst:
            while chunk := src.read(1 << 20):
                dst.write(chunk)
    with zipfile.ZipFile(inner) as z:
        for name in sorted(z.namelist()):
            if "database_description/" in name and name.lower().endswith(".csv") and "__MACOSX" not in name:
                rel = name.split("dev_databases/", 1)[-1]
                dest = out / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                data = z.read(name)
                dest.write_bytes(data)
                total += len(data)
                n += 1
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"bird_dev: {n} description CSVs, {total} bytes (archive {archive_size} deleted)")
    return {
        "id": "bird_dev", "name": "BIRD benchmark dev set - database_description CSVs + dev_tables.json",
        "url": "https://bird-bench.github.io/ (archive: " + BIRD_URL + ")",
        "license": "CC BY-SA 4.0", "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "retrieved_at": now(), "sha256": archive_sha, "size_bytes": total,
        "contains_personal_data": False,
        "notes": f"sha256 is of the official dev.zip ({archive_size} bytes), which was downloaded, stripped to "
                 f"{n} database_description CSVs plus dev_tables.json, and deleted. size_bytes is the kept "
                 "metadata. SQLite data files are never extracted or retained.",
    }


def simple(id_, name, url, license_, license_url, rel, notes) -> dict:
    dest = RAW / id_ / rel
    fetch(url, dest)
    size = dest.stat().st_size
    print(f"{id_}: {size} bytes")
    return {
        "id": id_, "name": name, "url": url, "license": license_, "license_url": license_url,
        "retrieved_at": now(), "sha256": sha256_file(dest), "size_bytes": size,
        "contains_personal_data": False, "notes": notes,
    }


def main() -> int:
    entries = [
        get_bird(),
        simple("spider", "Spider text-to-SQL schemas (tables.json)", SPIDER_URL,
               "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/", "tables.json",
               "Schema metadata only (db ids, table and column names, types, keys). License per the Spider "
               "project site (yale-lily.github.io/spider); the GitHub repo code is Apache-2.0."),
        simple("synthea_dictionary", "Synthea CSV file data dictionary", SYNTHEA_URL,
               "Apache-2.0", "https://github.com/synthetichealth/synthea/blob/master/LICENSE",
               "CSV-File-Data-Dictionary.md",
               "Documentation of column names of the Synthea CSV exporter. Synthea output is fully synthetic; "
               "no records downloaded."),
        simple("gretel_pii_finance_en", "gretelai/synthetic_pii_finance_multilingual (English train split)",
               GRETEL_URL, "Apache-2.0", "https://www.apache.org/licenses/LICENSE-2.0",
               "English_train.parquet",
               "Synthetic financial documents with labelled PII spans (LLM-generated, fictional). Only the English "
               "train parquet is fetched; a subset is processed by clean.py."),
    ]
    SOURCES.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", SOURCES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
