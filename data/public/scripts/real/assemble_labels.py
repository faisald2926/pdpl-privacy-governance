"""Merge annotations into the labelled real-data files (Phase 8).

    cd backend
    uv run python -I ../data/public/scripts/real/assemble_labels.py test     # once, then freeze
    uv run python -I ../data/public/scripts/real/assemble_labels.py traindev

- test: two blind annotators (`labels/test_01_A.tsv`, `labels/test_01_B.tsv`); where they agree
  on type and category their label is final, otherwise the independent adjudicator's
  (`labels/test_01_adjudicated.tsv`). Writes data/public/real/public_real_v1_test.jsonl and
  its sha256 to data/public/real/CHECKSUMS (the freeze), with the kappa from agreement.py.
- traindev: one LLM-assisted annotator per sheet (`labels/<sheet>.tsv`, rules pre-label
  shown), spot-checked; writes data/public/real/public_real_v1.jsonl.

NDMO level, identifier strength and the sensitive floor follow the taxonomy
(`derive_labels`), as in the gold set.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
if str(REPO / "backend") not in sys.path:
    sys.path.insert(0, str(REPO / "backend"))

from app.modules.discovery.taxonomy import derive_labels, max_pdpl, taxonomy  # noqa: E402

RAW = Path(os.environ.get("MIZAN_PUBLIC_RAW", "S:/mizan-ft-cache/public-raw")) / "annotate"
OUT = REPO / "data" / "public" / "real"
TRAINDEV_SHEETS = ("dev_01", *(f"train_{i:02d}" for i in range(1, 7)))


def read(path: Path) -> dict[str, dict[str, str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    head = [h.strip() for h in lines[0].split("\t")]
    out = {}
    for line in lines[1:]:
        if not line.strip():
            continue
        cells = (line.split("\t") + [""] * len(head))[: len(head)]
        row = {k: v.strip() for k, v in zip(head, cells, strict=True)}
        out[row["id"]] = row
    return out


def finish(meta: dict[str, Any], label: dict[str, str], extra: dict[str, Any]) -> dict[str, Any]:
    types = taxonomy().types
    type_key = label["type"] if label["type"] in types else "unknown"
    flags = tuple(sorted(f.strip() for f in label.get("flags", "").split(",") if f.strip()))
    pdpl, all_flags, ndmo = derive_labels(type_key, flags)
    stated = label.get("pdpl", pdpl)
    if stated in ("non_personal", "personal", "sensitive"):
        pdpl = max_pdpl(pdpl, stated)
    spec = taxonomy().type(type_key)
    keep = ("id", "source", "table", "column", "header", "comment", "data_type", "language")
    return {
        **{k: meta[k] for k in keep},
        "type": type_key,
        "pdpl": pdpl,
        "flags": list(all_flags),
        "ndmo": ndmo,
        "identifier": spec.identifier,
        "domain": spec.domain,
        "confidence": label.get("confidence", ""),
        "note": label.get("note", "")[:160],
        **extra,
        "split": meta["split"],
    }


def write(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in sorted(rows, key=lambda r: (r["table"], r["column"])):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    columns = {
        r["id"]: r
        for r in (
            json.loads(line)
            for line in (OUT / "columns.jsonl").read_text(encoding="utf-8").splitlines()
            if line
        )
    }
    if mode == "test":
        a = read(RAW / "labels" / "test_01_A.tsv")
        b = read(RAW / "labels" / "test_01_B.tsv")
        adj_path = RAW / "labels" / "test_01_adjudicated.tsv"
        adj = read(adj_path) if adj_path.is_file() else {}
        rows = []
        for cid, meta in columns.items():
            if meta["split"] != "test":
                continue
            la, lb = a[cid], b[cid]
            agree = la["type"] == lb["type"] and la["pdpl"] == lb["pdpl"]
            final = la if agree else adj[cid]
            rows.append(
                finish(
                    meta,
                    final,
                    {
                        "label_source": "llm_double_annotated" + ("" if agree else "_adjudicated"),
                        "annotations": {
                            "a": f"{la['type']}/{la['pdpl']}",
                            "b": f"{lb['type']}/{lb['pdpl']}",
                        },
                    },
                )
            )
        path = OUT / "public_real_v1_test.jsonl"
        write(path, rows)
        agreement = json.loads((RAW / "labels" / "agreement.json").read_text("utf-8"))
        (OUT / "agreement_test.json").write_text(
            json.dumps(
                {
                    **agreement,
                    "adjudicated": len(adj),
                    "rule": "type and category equal: that label; otherwise an independent "
                    "adjudicator (third LLM agent) decides from the guideline",
                },
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        (OUT / "CHECKSUMS").write_text(f"{digest}  public_real_v1_test.jsonl\n", encoding="utf-8")
        print(f"test rows {len(rows)}; sha256 {digest}")
        return 0
    if mode == "traindev":
        labels: dict[str, dict[str, str]] = {}
        for sheet in TRAINDEV_SHEETS:
            labels.update(read(RAW / "labels" / f"{sheet}.tsv"))
        rows = []
        missing = 0
        for cid, meta in columns.items():
            if meta["split"] == "test":
                continue
            if cid not in labels:
                missing += 1
                continue
            rows.append(finish(meta, labels[cid], {"label_source": "llm_assisted_rules_prelabel"}))
        write(OUT / "public_real_v1.jsonl", rows)
        print(f"train/dev rows {len(rows)}; missing {missing}")
        return 0
    print("usage: assemble_labels.py test|traindev", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
