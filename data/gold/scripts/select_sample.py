"""Select the stratified candidate sample for the gold set (deterministic, seeded).

Reads ../public/processed/columns.jsonl, writes candidates.jsonl next to this package.
Over-samples privacy-relevant / hard columns (keyword hit) and keeps a share of plain
non-personal columns as look-alikes.
"""
from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from pathlib import Path

GOLD = Path(__file__).resolve().parent.parent
COLS = GOLD.parent / "public" / "processed" / "columns.jsonl"

SPIDER_DBS = """hospital_1 insurance_fnol insurance_policies insurance_and_eClaims student_assessment dog_kennels
hr_1 department_store voter_1 voter_2 loan_1 customers_card_transactions customers_and_addresses e_government
driving_school behavior_monitoring club_1 school_bus allergy_1 pets_1 store_1 sakila_1 chinook_1 apartment_rentals
small_bank_1 twitter_1 company_employee e_learning county_public_safety tracking_grants_for_research student_1
scholar perpetrator election_representative gymnast wedding""".split()

QUOTA = {"bird_dev": 19, "synthea": 50, "spider": 7}  # per database
HINT = re.compile(
    r"name|mail|phone|fax|addr|street|city|zip|post|birth|dob|age|gender|sex|race|ethnic|nation|religio|"
    r"ssn|passport|license|licen|id_?num|salary|wage|income|credit|card|iban|account|balance|pass|pwd|login|user|"
    r"ip|lat|lon|geo|photo|image|health|diagn|disease|allerg|medic|drug|blood|patient|insur|claim|disab|"
    r"child|minor|student|grade|criminal|arrest|crime|death|kill|injur|marital|married|spouse|parent|guardian|"
    r"employee|manager|vat|tax|code|ref|comment|note|desc|contact|device|session|token|bio|dna|gene|position|"
    r"cost|price|amount|payment|consent|vote|party|poll|score|rating|complain|behavio|incident",
    re.I,
)


def main() -> None:
    rows = [json.loads(l) for l in COLS.read_text(encoding="utf-8").splitlines()]
    by_db: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        if r["source_dataset"] == "spider" and r["database"] not in SPIDER_DBS:
            continue
        key = "synthea" if r["source_dataset"] == "synthea_dictionary" else r["source_dataset"]
        by_db[(key, r["database"])].append(r)
    rng = random.Random(20261123)
    out = []
    for (src, db), cols in sorted(by_db.items()):
        n = QUOTA[src]
        hits = [c for c in cols if HINT.search(c["column"]) or HINT.search(c["description"] or "")]
        rest = [c for c in cols if c not in hits]
        rng.shuffle(hits)
        rng.shuffle(rest)
        want_hits = min(len(hits), max(1, round(n * 0.7)))
        pick = hits[:want_hits] + rest[: n - want_hits]
        if len(pick) < n:
            pick += hits[want_hits : want_hits + (n - len(pick))]
        pick.sort(key=lambda c: (c["table"], c["column"]))
        out += pick[:n]
    with (GOLD / "candidates.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(len(out), "candidates from", len({(r["source_dataset"], r["database"]) for r in out}), "databases")


if __name__ == "__main__":
    main()
