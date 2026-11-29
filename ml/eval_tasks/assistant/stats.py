"""Paired statistics of an assistant run: accuracy with 95% Wilson intervals per engine and
language, the exact McNemar test on the questions only one engine got right, and latency.

    uv run python ../ml/eval_tasks/assistant/stats.py assistant_round3_answers.json
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[3] / "backend/app/modules/assistant/eval_results"


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(100 * (centre - half), 1), round(100 * (centre + half), 1))


def mcnemar_exact(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "assistant_round3_answers.json"
    data = json.loads((RESULTS / name).read_text("utf-8"))
    out: dict[str, object] = {}
    rows = {e: {r["id"]: r for r in data[e]} for e in ("ai", "fallback") if e in data}
    for engine, by_id in rows.items():
        all_rows = list(by_id.values())
        k = sum(r["judge"]["correct"] for r in all_rows)
        entry: dict[str, object] = {
            "correct": f"{k}/{len(all_rows)} = {100 * k / len(all_rows):.1f}%",
            "ci95": wilson(k, len(all_rows)),
        }
        for lang in ("en", "ar"):
            subset = [r for r in all_rows if r["lang"] == lang]
            kk = sum(r["judge"]["correct"] for r in subset)
            entry[lang] = f"{kk}/{len(subset)} ({wilson(kk, len(subset))})"
        seconds = [r["seconds"] for r in all_rows]
        entry["latency"] = {
            "p50": round(statistics.median(seconds), 2),
            "p90": round(quantile(seconds, 0.9), 2),
            "p95": round(quantile(seconds, 0.95), 2),
            "max": round(max(seconds), 2),
        }
        cats: dict[str, list[int]] = {}
        for r in all_rows:
            cats.setdefault(r["category"], [0, 0])
            cats[r["category"]][0] += int(r["judge"]["correct"])
            cats[r["category"]][1] += 1
        entry["by_category"] = {c: f"{a}/{b}" for c, (a, b) in sorted(cats.items())}
        out[engine] = entry
    if len(rows) == 2:
        ai, fb = rows["ai"], rows["fallback"]
        only_ai = sorted(i for i in ai if ai[i]["judge"]["correct"] and not fb[i]["judge"]["correct"])
        only_fb = sorted(i for i in ai if fb[i]["judge"]["correct"] and not ai[i]["judge"]["correct"])
        either = sum(1 for i in ai if ai[i]["judge"]["correct"] or fb[i]["judge"]["correct"])
        out["paired"] = {
            "only_ai": len(only_ai),
            "only_fallback": len(only_fb),
            "mcnemar_exact_p": round(mcnemar_exact(len(only_ai), len(only_fb)), 3),
            "at_least_one_engine": f"{either}/{len(ai)}",
        }
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
