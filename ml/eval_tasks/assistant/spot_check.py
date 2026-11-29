"""Print the spot-check sample: AI answers (seed 7) with the tool outputs they were based on.

    uv run python ../ml/eval_tasks/assistant/spot_check.py > sample.txt
    uv run python ../ml/eval_tasks/assistant/spot_check.py --answers assistant_round3_answers.json

A reviewer reads every sampled answer, lists each factual claim (a name, number, level,
relationship, status or count about the organisation's data or risks, or a statement about how
Mizan works) and marks it supported when the tool outputs logged for that answer state it,
unsupported otherwise. Verdicts are recorded by hand in eval_results/<name>_spot_check.json.
The default is the first held-out run of the earlier phases (assistant_answers.json); round 3
uses its own answers file.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parents[2] / "backend/app/modules/assistant/eval_results"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--answers", default="assistant_answers.json")
    parser.add_argument("--n", type=int, default=12)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--engines", default="ai,fallback")
    args = parser.parse_args()
    answers = json.loads((RESULTS / args.answers).read_text("utf-8"))
    rng = random.Random(args.seed)
    ids = sorted({row["id"] for row in answers["ai"]})
    picked = sorted(rng.sample(ids, args.n))
    out = [f"sample (seed {args.seed}): {', '.join(picked)}"]
    for engine in args.engines.split(","):
        rows = {row["id"]: row for row in answers.get(engine, [])}
        for qid in picked:
            row = rows[qid]
            out.append(f"\n===== {engine} {qid} [{row['engine']}] {row['question']}")
            out.append(row["answer"])
            for tool in row.get("tool_outputs", []):
                out.append(f"--- tool {tool['tool']}: {tool['output'][:2500]}")
    sys.stdout.buffer.write("\n".join(out).encode("utf-8"))


if __name__ == "__main__":
    main()
