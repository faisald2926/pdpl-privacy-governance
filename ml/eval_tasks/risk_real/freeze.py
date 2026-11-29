"""Write the self-contained label files and their SHA-256 checksums (the freeze).

    python -I freeze.py

`real_descriptions_test.jsonl`: the 50 test descriptions with the adjudicated gold labels
(`labels/test_gold.jsonl`); `real_descriptions_traindev.jsonl`: train and dev descriptions with
annotator A's labels. Each row: id, split, lang, org_key, text, facts, data_types.
`CHECKSUMS` holds sha256 of every data and label file; the harness refuses a test file whose
checksum differs.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABELS = HERE / "labels"


def rows(path: Path) -> list[dict[str, object]]:
    return [json.loads(r) for r in path.read_text(encoding="utf-8").splitlines() if r.strip()]


def merged(split: set[str], labels: Path) -> list[str]:
    gold = {str(r["id"]): r for r in rows(labels)}
    out = []
    for row in rows(HERE / "descriptions.jsonl"):
        if row["split"] not in split:
            continue
        label = gold[str(row["id"])]
        keep = {k: row[k] for k in ("id", "split", "lang", "org_key", "text")}
        keep |= {"facts": label["facts"], "data_types": label["data_types"]}
        out.append(json.dumps(keep, ensure_ascii=False))
    return out


def main() -> None:
    targets = {
        "real_descriptions_test.jsonl": merged({"test"}, LABELS / "test_gold.jsonl"),
        "real_descriptions_traindev.jsonl": merged(
            {"train", "dev"}, LABELS / "traindev_annotator_a.jsonl"
        ),
    }
    for name, lines in targets.items():
        (HERE / name).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    files = [
        "descriptions.jsonl",
        *targets,
        *(f"labels/{p.name}" for p in sorted(LABELS.iterdir())),
    ]
    sums = [f"{hashlib.sha256((HERE / f).read_bytes()).hexdigest()}  {f}" for f in files]
    (HERE / "CHECKSUMS").write_text("\n".join(sums) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(sums))


if __name__ == "__main__":
    main()
