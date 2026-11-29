"""Merge the collected real excerpts and split them by organisation (run once, before labelling).

    python -I build_split.py <collected.jsonl> [...] > descriptions.jsonl

Every organisation (merged across languages: the Arabic and English pages of one body are one
organisation) goes to exactly one split. Groups are shuffled with a fixed seed and added to
`test` while they fit the per-stratum targets (English; Arabic from Saudi/GCC bodies; Arabic
translations published by other governments); the remaining groups are shuffled again and
split into `train` (the pool for prompt examples) and `dev` (prompt and threshold decisions).
"""

from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter, defaultdict

SEED = 20261129
TEST_TARGETS = {"en": 28, "ar_gcc": 9, "ar_open": 13}
TRAIN_SHARE = 0.4
GCC = {"SA", "OM", "QA", "AE", "BH", "KW"}
# Bodies whose pages were collected in both languages under slightly different names.
MERGE = {
    "Australian Bureau of Statistics (ABS)": "Australian Bureau of Statistics",
    "Home Office (UK)": "Home Office",
    "European Commission (Travel to Europe: EES/ETIAS)": "European Commission",
}


def org_key(row: dict[str, str]) -> str:
    name = row["org"].split(" / ")[0].strip()
    name = MERGE.get(name, name)
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def stratum(row: dict[str, str]) -> str:
    if row["lang"] == "en":
        return "en"
    return "ar_gcc" if row["org_country"] in GCC else "ar_open"


def main() -> None:
    rows = []
    for path in sys.argv[1:]:
        with open(path, encoding="utf-8") as handle:
            rows += [json.loads(line) for line in handle if line.strip()]
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        row["org_key"] = org_key(row)
        groups[row["org_key"]].append(row)
    rng = random.Random(SEED)
    keys = sorted(groups)
    rng.shuffle(keys)
    filled: Counter[str] = Counter()
    split: dict[str, str] = {}
    for key in keys:
        need = Counter(stratum(r) for r in groups[key])
        if all(filled[s] + n <= TEST_TARGETS[s] for s, n in need.items()):
            filled.update(need)
            split[key] = "test"
    rest = [k for k in keys if k not in split]
    rng.shuffle(rest)
    n_train = round(len(rest) * TRAIN_SHARE)
    for i, key in enumerate(rest):
        split[key] = "train" if i < n_train else "dev"
    out = sorted(rows, key=lambda r: r["id"])
    for row in out:
        row["split"] = split[row["org_key"]]
        print(json.dumps(row, ensure_ascii=False))
    counts = Counter((r["split"], r["lang"]) for r in out)
    orgs = Counter(split.values())
    print(f"split: {dict(sorted(counts.items()))}; organisations: {dict(orgs)}", file=sys.stderr)


if __name__ == "__main__":
    main()
