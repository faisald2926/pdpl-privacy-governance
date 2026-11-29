"""Agreement between the two blind test annotators (Cohen's kappa) and the adjudication sheet.

    cd backend
    uv run python -I ../data/public/scripts/real/agreement.py

Reads $MIZAN_PUBLIC_RAW/annotate/labels/test_01_{A,B}.tsv, prints kappa on the PDPL category
and on the type (counts only: the person running it does not read test rows), and writes
annotate/adjudicate_test.txt: every row where the annotators disagree on the type or the
category, with both labels, for an independent adjudicator.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

RAW = Path(os.environ.get("MIZAN_PUBLIC_RAW", "S:/mizan-ft-cache/public-raw")) / "annotate"


def read(path: Path) -> dict[str, dict[str, str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    head = lines[0].split("\t")
    out = {}
    for line in lines[1:]:
        if not line.strip():
            continue
        cells = (line.split("\t") + [""] * len(head))[: len(head)]
        row = dict(zip(head, cells, strict=True))
        out[row["id"]] = row
    return out


def kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    a = read(RAW / "labels" / "test_01_A.tsv")
    b = read(RAW / "labels" / "test_01_B.tsv")
    ids = sorted(set(a) & set(b))
    missing = sorted(set(a) ^ set(b))
    pa = [a[i]["pdpl"] for i in ids]
    pb = [b[i]["pdpl"] for i in ids]
    ta = [a[i]["type"] for i in ids]
    tb = [b[i]["type"] for i in ids]
    result = {
        "rows": len(ids),
        "missing_in_one": len(missing),
        "pdpl_agreement": round(sum(x == y for x, y in zip(pa, pb, strict=True)) / len(ids), 4),
        "pdpl_kappa": round(kappa(pa, pb), 4),
        "type_agreement": round(sum(x == y for x, y in zip(ta, tb, strict=True)) / len(ids), 4),
        "type_kappa": round(kappa(ta, tb), 4),
        "disagree_pdpl": sum(x != y for x, y in zip(pa, pb, strict=True)),
        "disagree_type_only": sum(
            x == y and s != t for x, y, s, t in zip(pa, pb, ta, tb, strict=True)
        ),
    }
    print(json.dumps(result, indent=1))
    (RAW / "labels" / "agreement.json").write_text(json.dumps(result, indent=1), "utf-8")
    sheet = (RAW / "test_01.txt").read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    block: list[str] = []
    pending: list[str] = []
    for line in [*sheet, "## end"]:
        if line.startswith("## "):
            if pending:
                out.extend(block)
                out.extend(pending)
            block, pending = [line], []
            continue
        if line.startswith("r_"):
            rid = line.split(" | ", 1)[0]
            if (
                rid in a
                and rid in b
                and (a[rid]["pdpl"] != b[rid]["pdpl"] or a[rid]["type"] != b[rid]["type"])
            ):
                la, lb = a[rid], b[rid]
                pending.append(
                    f"{line}\n    annotator 1: {la['type']}/{la['pdpl']} flags={la['flags']}"
                    f" ({la['confidence']}; {la.get('note', '')})\n    annotator 2:"
                    f" {lb['type']}/{lb['pdpl']} flags={lb['flags']} ({lb['confidence']};"
                    f" {lb.get('note', '')})"
                )
        elif line.strip():
            block.append(line)
    (RAW / "adjudicate_test.txt").write_text("\n".join(out) + "\n", "utf-8")
    print(f"adjudication sheet: {sum(1 for x in out if x.startswith('r_'))} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
