"""Evaluate `notes.draft` on every seeded Rawabi table and processing activity.

For each object the facts come from the installed Discovery and Risk explore capabilities
(exactly what the product uses), then the note is drafted three ways: the deterministic
template, `qwen3:8b` (the default) and `iKhalid/ALLaM:7b` (temperature 0, JSON schema through
Ollama `format`, the shipped guards). Measured:
guard rejections by reason, the fallback rate and reason, and latency (wall time of the original
model call, cached). A deterministic sample is written for the human-style rubric (`rubric.json`).

Model answers are cached in `cache/` (key = sha256 of model + prompts + schema), so `--offline`
reproduces every number without a GPU. The objects are fictional (synthetic Rawabi Retail).

    cd backend
    # DATABASE_URL = a database seeded with `seed-demo` (the Docker stack's, read only)
    uv run python ../ml/eval_tasks/notes/run_eval.py --models template
    uv run python ../ml/eval_tasks/notes/run_eval.py --models qwen3:8b --start 0 --limit 12
    uv run python ../ml/eval_tasks/notes/run_eval.py --offline   # report only

Before any model batch the script refuses to run if a Fortnite process is present (shared GPU),
and it unloads the model (`ollama stop`) at the end of the batch.
"""

from __future__ import annotations

import argparse
import statistics
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # ml/eval_tasks (common.py)

from common import BACKEND, KEEP_ALIVE, OLLAMA_URL, CachingProvider, write_json  # noqa: E402

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.ai.providers import OllamaProvider  # noqa: E402
from app.core.ai.service import AiService  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.contracts.catalog import CATALOG_QUERY, CatalogExploreQuery  # noqa: E402
from app.core.contracts.risk import RISK_QUERY, RiskExploreQuery  # noqa: E402
from app.core.db import Database  # noqa: E402
from app.core.notes.drafting import draft_note, template_result  # noqa: E402
from app.core.notes import templates  # noqa: E402
from app.core.notes.facts import DraftFacts, catalog_table, risk_activity  # noqa: E402
from app.core.notes.guards import GuardReport, NameIndex, guard_text  # noqa: E402
from app.core.registry import ModuleRegistry  # noqa: E402

MODELS = ("qwen3:8b", "iKhalid/ALLaM:7b")
CACHE = HERE / "cache"
RESULTS = HERE / "results"
DEMO_SOURCE = "Rawabi Retail"
TIMEOUT_S = 180.0


def fortnite_running() -> bool:
    try:
        out = subprocess.run(
            ["tasklist"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,  # noqa: S607
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return True  # cannot tell: stay on the safe side
    return "fortnite" in out.casefold()


def unload(model: str) -> None:
    subprocess.run(["ollama", "stop", model], check=False, timeout=60)  # noqa: S603, S607


def registry() -> ModuleRegistry:
    return ModuleRegistry.discover(get_settings())


def objects(session: Any, reg: ModuleRegistry) -> list[DraftFacts]:
    catalog = reg.capability(CATALOG_QUERY, session)
    risk = reg.capability(RISK_QUERY, session)
    if not isinstance(catalog, CatalogExploreQuery) or not isinstance(risk, RiskExploreQuery):
        raise SystemExit("explore capabilities missing: Discovery and Risk must be enabled")
    source = next(s for s in catalog.sources() if s.name == DEMO_SOURCE)
    facts = [catalog_table(catalog, t.id, None) for t in catalog.tables(source_id=source.id)]
    facts += [risk_activity(risk, a.id) for a in risk.activities()]
    return facts


def guard_template(f: DraftFacts) -> GuardReport:
    report = GuardReport()
    names, numbers = NameIndex(f.names), f.numbers
    for lang in ("ar", "en"):
        parts = templates.sections(f, lang)
        for text in [parts["about"], *parts["points"]]:
            guard_text(text, names, numbers, report, lang=lang)
        for text in parts["questions"]:
            guard_text(text, names, numbers, report, question=True, lang=lang)
    return report


def object_id(facts: DraftFacts) -> str:
    return f"{facts.facts_key}:{facts.subject.en}"


def run_approach(name: str, facts: list[DraftFacts], offline: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if name == "template":
        for f in facts:
            result = template_result(f, "evaluation")
            result.guard = guard_template(f)  # the template is never guarded; check it here
            rows.append(_row(f, name, result, None))
        return rows
    inner = None if offline else OllamaProvider(OLLAMA_URL, keep_alive=KEEP_ALIVE)
    provider = CachingProvider(inner, cache_dir=CACHE)
    ai = AiService(provider, models={"notes.draft": name}, timeout_s=TIMEOUT_S)
    for f in facts:
        before = len(provider.seconds)
        result = draft_note(f, ai)
        seconds = provider.seconds[before] if len(provider.seconds) > before else None
        if result.fallback_reason == "not_cached":
            rows.append({"object": object_id(f), "approach": name, "missing": True})
            continue
        rows.append(_row(f, name, result, seconds))
        if not offline:
            print(f"  {name}: {object_id(f)} -> {result.generator} {result.fallback_reason or ''}")
    return rows


def _row(f: DraftFacts, name: str, result: Any, seconds: float | None) -> dict[str, Any]:
    return {
        "object": object_id(f),
        "kind": f.facts_key,
        "approach": name,
        "generator": result.generator,
        "fallback_reason": result.fallback_reason,
        "guard": result.guard.as_dict(),
        "seconds": seconds,
        "body": result.body,
    }


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    done = [r for r in rows if not r.get("missing")]
    if not done:
        return {"n": 0, "missing": len(rows)}
    checked = sum(r["guard"]["checked"] for r in done)
    dropped: Counter[str] = Counter()
    for r in done:
        dropped.update(r["guard"]["dropped"])
    with_drop = sum(1 for r in done if r["guard"]["dropped"])
    fallbacks = Counter(r["fallback_reason"] for r in done if r["generator"] == "template")
    seconds = sorted(r["seconds"] for r in done if r["seconds"] is not None)
    return {
        "n": len(done),
        "missing": len(rows) - len(done),
        "model_used": sum(1 for r in done if r["generator"] == "model"),
        "fallback_rate": round(sum(fallbacks.values()) / len(done), 3),
        "fallbacks": dict(fallbacks),
        "sentences_checked": checked,
        "sentences_dropped": dict(sorted(dropped.items())),
        "dropped_share": round(sum(dropped.values()) / checked, 3) if checked else None,
        "drafts_with_a_drop": with_drop,
        "latency_s": {
            "median": round(statistics.median(seconds), 1),
            "p90": round(seconds[int(0.9 * (len(seconds) - 1))], 1),
            "max": round(seconds[-1], 1),
        }
        if seconds
        else None,
    }


SAMPLE_EVERY = 6  # rubric sample: every 6th object (tables and activities in list order)


def write_sample() -> None:
    """The rubric sample (from the saved results): every SAMPLE_EVERY-th object, each approach."""
    import json

    report = json.loads((RESULTS / "notes_draft_eval.json").read_text(encoding="utf-8"))
    names = sorted({r["object"] for r in report["rows"]}, key=lambda o: o)
    chosen = names[::SAMPLE_EVERY]
    lines = ["# Rubric sample (generated by run_eval.py --sample)", ""]
    for obj in chosen:
        lines.append(f"## {obj}")
        for row in report["rows"]:
            if row["object"] == obj and not row.get("missing"):
                lines += [
                    f"### {row['approach']} ({row['generator']}, {row['fallback_reason']})",
                    "",
                    row["body"],
                    "",
                ]
    (RESULTS / "rubric_sample.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"sample: {len(chosen)} objects -> results/rubric_sample.md")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", default="template," + ",".join(MODELS))
    parser.add_argument("--offline", action="store_true", help="cached answers only")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sample", action="store_true", help="write the rubric sample only")
    args = parser.parse_args()
    if args.sample:
        write_sample()
        return

    settings = get_settings()
    db = Database(settings.database_url, pool_size=1)
    try:
        with db.session() as session:
            all_facts = objects(session, registry())
    finally:
        db.dispose()
    batch = all_facts[args.start : args.start + args.limit] if args.limit else all_facts
    print(f"{len(all_facts)} objects; this run: {len(batch)}")

    # 1. Call the requested models on this batch (fills the cache). One model at a time.
    for name in [a.strip() for a in args.models.split(",") if a.strip()]:
        if name == "template" or args.offline:
            continue
        if fortnite_running():
            raise SystemExit("A Fortnite process is running: no model calls (shared GPU).")
        try:
            run_approach(name, batch, offline=False)
        finally:
            unload(name)

    # 2. Report every approach over every object from the cache (missing answers are counted).
    approaches = ["template", *MODELS]
    rows: list[dict[str, Any]] = []
    for name in approaches:
        rows += run_approach(name, all_facts, offline=True)
    report = {
        "protocol": {
            "objects": "every table of the seeded Rawabi Retail source and every processing "
            "activity of the risk register; facts from the explore capabilities",
            "providers": "the installed Discovery and Risk explore capabilities",
            "approaches": approaches,
            "settings": "temperature 0, JSON schema via Ollama format, think false, "
            f"timeout {TIMEOUT_S:.0f} s, guards and fallback exactly as shipped",
            "latency": "wall time of the original model call (RTX 3070 8 GB, shared GPU)",
        },
        "objects": len(all_facts),
        "summary": {n: summarise([r for r in rows if r["approach"] == n]) for n in approaches},
        "rows": rows,
    }
    write_json(RESULTS / "notes_draft_eval.json", report)
    for name, block in report["summary"].items():
        print(name, {k: v for k, v in block.items() if k != "latency_s"}, block.get("latency_s"))


if __name__ == "__main__":
    main()
