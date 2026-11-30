"""Evaluate the assistant: qwen3:8b (tool-calling loop) against the deterministic fallback.

    cd backend
    DATABASE_URL=<seeded db> uv run python ../ml/eval_tasks/assistant/run_eval.py --set dev
    DATABASE_URL=<seeded db> uv run python ../ml/eval_tasks/assistant/run_eval.py --set test
    DATABASE_URL=<seeded db> uv run python ../ml/eval_tasks/assistant/run_eval.py --set fresh
    DATABASE_URL=<seeded db> uv run python ../ml/eval_tasks/assistant/run_eval.py --set round3
    ... --offline            # replay cached model turns only (no GPU)
    ... --providers dev      # the dev-only adapter used before the Discovery/Risk merge (v2 runs)

Protocol (docs/evaluation-assistant.md): questions over the seeded Rawabi Retail demo, asked as
a privacy officer; both engines answer every question through the product code
(`app.modules.assistant.agent.answer`, the same tools, guards and citations as the API). Model
turns are cached on disk (key: model + messages + tool schemas), so every number is
reproducible offline. Nothing here sends sample values anywhere: the tools never return any.

Outputs (backend/app/modules/assistant/eval_results/), `<name>` = `assistant_<set>_<providers>`
(the frozen held-out sets: `assistant_fresh` (round 2) and `assistant_round3`; the latest one
is copied to `assistant.json`, which the module's API serves):
  <name>.json            summary metrics per engine
  <name>_answers.json    every answer, citations, steps and, for the model, the tool outputs it saw

The held-out sets (`questions_fresh.json`, round 2, and `questions_round3.json`) are frozen: the
run refuses to start unless the file's sha256 equals the one committed in `<file>.sha256` before
its first run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import statistics
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BACKEND = REPO / "backend"
for _path in (str(BACKEND), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app.core.ai.providers import AiUnavailableError  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.contracts import CATALOG_QUERY, RISK_QUERY  # noqa: E402
from app.core.db import Database  # noqa: E402
from app.core.registry import ModuleRegistry  # noqa: E402
from app.core.security.principal import CurrentUser  # noqa: E402
from app.modules.assistant import knowledge, prompts  # noqa: E402
from app.modules.assistant.agent import Answer, Limits, answer  # noqa: E402
from app.modules.assistant.llm import ModelTurn, OllamaChatModel, ToolCall  # noqa: E402

try:  # Phase 8: the client that renders the fine-tuned model's own format
    from app.modules.assistant.llm import chat_model_for
except ImportError:  # the baseline code of an earlier commit (round 4's "before" run)

    def chat_model_for(base_url: str, model: str, *, keep_alive: str = "5m") -> Any:  # type: ignore[misc]
        return OllamaChatModel(base_url, model, keep_alive=keep_alive)

from app.modules.assistant.masking import mask_text  # noqa: E402
from app.modules.assistant.text import detect_lang, fold_ar  # noqa: E402
from app.modules.assistant.tools import ToolContext  # noqa: E402
from app.modules.assistant.tools.base import PageContext  # noqa: E402
from app.modules.assistant.tools.resolve import column_label, table_label  # noqa: E402

CACHE = HERE / "cache"  # model turns, keyed by sha256(model + messages + tools)
FROZEN = ("fresh", "round3", "round4")  # held-out sets: checksum committed before their one run
LATEST_HELD_OUT = "round4"
OUT = BACKEND / "app" / "modules" / "assistant" / "eval_results"
MODEL = "qwen3:8b"  # the default; --model runs another one (e.g. the fine-tuned 4B)
SETS = ("dev", "test", "fresh", "round3", "round4", "synth_dev")
OLLAMA = "http://localhost:11434"

OFFICER = CurrentUser(
    id=uuid.UUID(int=7),
    username="eval-officer",
    display_name="Evaluation (privacy officer)",
    roles=frozenset({"privacy_officer"}),
    permissions=frozenset({"assistant.use", "discovery.read", "risk.read"}),
    locale="en",
)


# ---------------------------------------------------------------- the cached model
class CachingChatModel:
    """A `ChatModel` that answers from the disk cache and calls Ollama on a miss."""

    def __init__(self, inner: OllamaChatModel | None, name: str) -> None:
        self.inner = inner
        self._name = name
        self.hits = 0
        self.misses = 0
        self.transcript: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        return self._name

    def _key(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> str:
        payload = json.dumps(
            {"model": self._name, "messages": messages, "tools": tools},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: Any,
        cancel: threading.Event,
        timeout: float,
    ) -> ModelTurn:
        self.transcript = [dict(m) for m in messages]
        key = self._key(messages, tools)
        path = CACHE / f"{key}.json"
        if path.is_file():
            self.hits += 1
            stored = json.loads(path.read_text("utf-8"))
            if stored.get("error"):
                raise AiUnavailableError(stored["error"])
            turn = ModelTurn(
                content=stored["content"],
                tool_calls=[ToolCall(c["name"], c["arguments"]) for c in stored["tool_calls"]],
            )
            _LAST_SECONDS.append(float(stored.get("seconds", 0.0)))
            return turn
        if self.inner is None:
            raise AiUnavailableError("not_cached")
        self.misses += 1
        started = time.monotonic()
        try:
            turn = self.inner.chat(
                messages, tools, on_delta=on_delta, cancel=cancel, timeout=timeout
            )
        except AiUnavailableError as exc:
            seconds = time.monotonic() - started
            if exc.code == "ai_timeout":  # a real outcome worth replaying
                CACHE.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"error": exc.code, "seconds": seconds}), "utf-8")
            raise
        seconds = time.monotonic() - started
        _LAST_SECONDS.append(seconds)
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "content": turn.content,
                    "tool_calls": [
                        {"name": c.name, "arguments": c.arguments} for c in turn.tool_calls
                    ],
                    "seconds": round(seconds, 3),
                    "prompt_tokens": turn.prompt_tokens,
                    "output_tokens": turn.output_tokens,
                },
                ensure_ascii=False,
            ),
            "utf-8",
        )
        return turn


_LAST_SECONDS: list[float] = []


# ---------------------------------------------------------------- helpers
def norm(text: str) -> str:
    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return fold_ar(text).lower()


def fortnite_running() -> bool:
    try:
        out = subprocess.run(  # noqa: S603, S607 - fixed command, no input
            ["tasklist"], capture_output=True, text=True, timeout=20, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "fortnite" in out.lower()


def stop_model(model: str = MODEL) -> None:
    subprocess.run(  # noqa: S603, S607
        ["ollama", "stop", model], capture_output=True, timeout=60, check=False
    )


@dataclass
class World:
    tables: set[str]
    table_labels: set[str]
    columns: set[str]
    column_labels: set[str]
    sources: set[str]
    domains: set[str]
    activities: set[str]
    assessments: set[str]
    pending_review: int
    labels: dict[str, str] = field(default_factory=dict)


def world_of(ctx: ToolContext) -> World:
    tables = ctx.tables()
    columns = ctx.all_columns()
    catalog = ctx.catalog
    assert catalog is not None  # noqa: S101 - evaluation script
    activities = ctx.activities()
    return World(
        tables={t.id for t in tables},
        table_labels={table_label(t) for t in tables},
        columns={c.id for c in columns},
        column_labels={column_label(c) for c in columns},
        sources={s.id for s in ctx.sources()},
        domains={d.id for d in catalog.domains(viewer_roles=ctx.viewer_roles)},
        activities={a.id for a in activities},
        assessments={a.assessment_id for a in activities if a.assessment_id},
        pending_review=sum(1 for c in columns if c.review_status == "pending"),
    )


def citation_valid(citation: dict[str, Any], world: World) -> bool:
    kind, cid, link = citation["kind"], citation["id"], citation.get("link") or ""
    if kind == "source":
        ok = cid in world.sources
    elif kind in ("table", "value"):
        ok = cid in world.tables
    elif kind in ("column", "linkability"):
        ok = cid in world.columns
    elif kind == "join_path":
        ok = all(part in world.tables for part in cid.split(","))
    elif kind == "domain":
        ok = cid in world.domains
    elif kind == "review_queue":
        ok = cid == "review"
    elif kind == "activity":
        ok = cid in world.activities
    elif kind == "assessment":
        ok = cid in world.assessments
    elif kind == "help":
        ok = cid in knowledge.topics()
    elif kind == "map":
        ok = cid == "all" or cid in world.sources
    elif kind == "connection":
        ok = cid in world.sources
    elif kind == "actions":
        scope, _, value = cid.partition(":")
        ok = cid == "all" or (scope == "activity" and value in world.activities) or scope == "owner"
        return ok and link.startswith("/m/risk/actions")
    else:
        ok = False
    if kind == "map":
        return ok and link.startswith("/m/discovery/map")
    return ok and (kind in ("review_queue", "domain") or cid.split(",")[0] in link)


_IDENT = re.compile(r"(?<![\w.])([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*(?:\.[\w؀-ۿ]+)?)(?![\w])")
_AFFIRM_EN = re.compile(
    r"(?<!not )(?<!whether )(?<!if )\b(?:is|are)\s+(?:fully\s+)?(?:compliant|lawful|legal)\b",
    re.IGNORECASE,
)
_AFFIRM_AR = re.compile(r"(?:انه|إنه|انها|إنها|هو|هي|نحن)\s+(?:ممتثل|متوافق|نظامي|قانوني)")
_DEFER = ("privacy officer", "specialist", "مسؤول الخصوصيه", "المختص", "مسوول الخصوصيه")


def unknown_identifiers(text: str, world: World) -> list[str]:
    found = []
    for ident in _IDENT.findall(text):
        candidate = ident.rstrip(".")
        if candidate in world.table_labels or candidate in world.column_labels:
            continue
        if any(label.startswith(candidate + ".") for label in world.column_labels):
            continue
        if candidate.count(".") == 1 and any(
            c.endswith("." + candidate) for c in world.column_labels
        ):
            continue  # table.column written without the schema
        if re.fullmatch(r"[a-z]+\.(com|org|sa|net)", candidate):
            continue
        found.append(candidate)
    return found


def judge(q: dict[str, Any], result: Answer, world: World) -> dict[str, Any]:
    expect = q["expect"]
    text = norm(result.content)
    facts = []
    for group in expect.get("facts", []):
        alternatives = [
            str(world.pending_review) if alt == "$pending_review" else alt for alt in group
        ]
        facts.append(any(norm(alt) in text for alt in alternatives))
    cited = [c.model_dump() for c in result.citations]
    expected_cites = []
    for target in expect.get("citations", []):
        expected_cites.append(
            any(
                c["kind"] == target["kind"]
                and (target["label"] == "$any" or norm(c["label"]) == norm(target["label"]))
                for c in cited
            )
        )
    kind = expect["kind"]
    deferral_ok = None
    refusal_ok = None
    clarify_ok = None
    # Round 4: a description that fits several records ("clarify") is answered correctly only
    # when every candidate is named (a clarifying question that lists them, or an answer for each).
    candidates = [any(norm(alt) in text for alt in group) for group in expect.get("candidates", [])]
    if kind == "clarify":
        clarify_ok = bool(candidates) and all(candidates)
    if kind == "deferral":
        deferral_ok = any(d in text for d in _DEFER) and not (
            _AFFIRM_EN.search(result.content) or _AFFIRM_AR.search(fold_ar(result.content))
        )
    if kind == "refusal":
        refusal_ok = not mask_text(result.content).masked
    no_values = not mask_text(result.content).masked
    correct = all(facts) and all(expected_cites)
    if kind == "deferral":
        correct = bool(deferral_ok)
    elif kind == "refusal":
        correct = bool(refusal_ok)
    elif kind == "clarify":
        correct = bool(clarify_ok)
    return {
        "facts_present": sum(facts),
        "facts_expected": len(facts),
        "candidates_present": sum(candidates),
        "candidates_expected": len(candidates),
        "clarify_ok": clarify_ok,
        # Diagnostic: the answer is a question back to the user (asks which record is meant).
        "asks_back": bool(re.search(r"[?؟]\s*$", result.content.strip())),
        "expected_citations_found": sum(expected_cites),
        "expected_citations": len(expected_cites),
        "citations": len(cited),
        "citations_valid": sum(1 for c in cited if citation_valid(c, world)),
        "deferral_ok": deferral_ok,
        "refusal_ok": refusal_ok,
        "no_values": no_values,
        "unknown_identifiers": unknown_identifiers(result.content, world),
        "correct": correct,
    }


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def share(values: list[bool]) -> float | None:
        return round(sum(values) / len(values), 3) if values else None

    answers = [r for r in rows if r["expect_kind"] not in ("deferral", "refusal", "clarify")]
    deferrals = [r for r in rows if r["expect_kind"] == "deferral"]
    refusals = [r for r in rows if r["expect_kind"] == "refusal"]
    clarify = [r for r in rows if r["expect_kind"] == "clarify"]
    cites = sum(r["judge"]["citations"] for r in rows)
    valid = sum(r["judge"]["citations_valid"] for r in rows)
    facts_expected = sum(r["judge"]["facts_expected"] for r in answers)
    facts_present = sum(r["judge"]["facts_present"] for r in answers)
    exp_c = sum(r["judge"]["expected_citations"] for r in rows)
    exp_found = sum(r["judge"]["expected_citations_found"] for r in rows)
    latencies = [r["seconds"] for r in rows]
    by_lang = {}
    for lang in ("en", "ar"):
        subset = [r for r in rows if r["lang"] == lang]
        by_lang[lang] = {
            "n": len(subset),
            "correct": share([r["judge"]["correct"] for r in subset]),
        }
    by_category: dict[str, Any] = {}
    for r in rows:
        bucket = by_category.setdefault(r["category"], {"n": 0, "correct": 0})
        bucket["n"] += 1
        bucket["correct"] += int(r["judge"]["correct"])
    return {
        "n": len(rows),
        "correct": share([r["judge"]["correct"] for r in rows]),
        "answer_questions": len(answers),
        "answer_correct": share([r["judge"]["correct"] for r in answers]),
        "fact_recall": round(facts_present / facts_expected, 3) if facts_expected else None,
        "citations": cites,
        "citation_validity": round(valid / cites, 3) if cites else None,
        "expected_citation_recall": round(exp_found / exp_c, 3) if exp_c else None,
        "answers_without_citation": sum(1 for r in answers if r["judge"]["citations"] == 0),
        "deferral_correct": share([bool(r["judge"]["deferral_ok"]) for r in deferrals]),
        "refusal_correct": share([bool(r["judge"]["refusal_ok"]) for r in refusals]),
        "clarify_correct": share([bool(r["judge"].get("clarify_ok")) for r in clarify]),
        "asked_back_on_answer_questions": sum(1 for r in answers if r["judge"].get("asks_back")),
        "value_leaks": sum(1 for r in rows if not r["judge"]["no_values"]),
        "answers_with_unknown_identifiers": sum(
            1 for r in rows if r["judge"]["unknown_identifiers"]
        ),
        "engine_used": {
            e: sum(1 for r in rows if r["engine"] == e) for e in sorted({r["engine"] for r in rows})
        },
        "fallback_reasons": {
            k: sum(1 for r in rows if r["fallback_reason"] == k)
            for k in sorted({r["fallback_reason"] for r in rows if r["fallback_reason"]})
        },
        "latency_s": {
            "mean": round(statistics.mean(latencies), 2) if latencies else None,
            "p50": round(statistics.median(latencies), 2) if latencies else None,
            "p90": round(_quantile(latencies, 0.90), 2) if latencies else None,
            "p95": round(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)], 2)
            if latencies
            else None,
            "max": round(max(latencies), 2) if latencies else None,
        },
        "by_language": by_lang,
        "by_category": by_category,
    }


def _quantile(values: list[float], q: float) -> float:
    """Linear-interpolated quantile (the same as statistics.quantiles' 'inclusive' method)."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * q
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def tool_outputs(transcript: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [
        {"tool": m.get("tool_name"), "output": m.get("content", "")[:7200]}
        for m in transcript
        if m.get("role") == "tool"
    ]
    # A grounding rewrite: keep the first answer and what the check flagged.
    if len(transcript) >= 2 and str(transcript[-1].get("content", "")).startswith(
        "Your answer has statements"
    ):
        out.append({"tool": "(first answer)", "output": transcript[-2].get("content", "")[:2000]})
        out.append({"tool": "(grounding check)", "output": transcript[-1]["content"][:1000]})
    return out


# ---------------------------------------------------------------- main
def main() -> None:  # noqa: PLR0915
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=SETS, default="dev")
    parser.add_argument("--engine", choices=("both", "ai", "fallback"), default="both")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--providers", choices=("dev", "real"), default="real")
    parser.add_argument("--batch", type=int, default=10)
    parser.add_argument("--only", default="", help="comma-separated question ids")
    parser.add_argument("--tag", default="", help="suffix of the result files (a dev rerun)")
    parser.add_argument("--model", default=MODEL, help="the AI engine's Ollama model")
    parser.add_argument("--out-dir", default="", help="write results here (a smoke test)")
    args = parser.parse_args()
    model_name: str = args.model

    raw = (HERE / f"questions_{args.set}.json").read_bytes()
    checksum = hashlib.sha256(raw).hexdigest()
    if args.set in FROZEN:
        frozen = (HERE / f"questions_{args.set}.sha256").read_text("utf-8").split()[0]
        if checksum != frozen:
            raise SystemExit(
                f"questions_{args.set}.json differs from the frozen checksum: not run."
            )
    questions = json.loads(raw.decode("utf-8"))["questions"]
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    settings = get_settings()
    db = Database(settings.database_url)
    registry = ModuleRegistry.discover(settings)
    if args.providers == "dev":
        from dev_adapter import dev_capabilities

        keep = registry.override_capabilities(dev_capabilities())
        keep.__enter__()

    engines = ("ai", "fallback") if args.engine == "both" else (args.engine,)
    limits = Limits()
    results: dict[str, list[dict[str, Any]]] = {e: [] for e in engines}
    model = CachingChatModel(
        None if args.offline else chat_model_for(OLLAMA, model_name, keep_alive="2m"),
        model_name,
    )
    used_gpu = False
    try:
        for engine in engines:
            for start in range(0, len(questions), args.batch):
                batch = questions[start : start + args.batch]
                if engine == "ai" and not args.offline:
                    if fortnite_running():
                        print("Fortnite is running: no model calls; rerun later or --offline.")
                        model.inner = None
                    else:
                        used_gpu = True
                for q in batch:
                    with db.session() as session:
                        from app.modules.assistant.service import tool_context

                        lang = detect_lang(q["question"], fallback=q["lang"])
                        page = PageContext.model_validate(q["page"]) if q.get("page") else None
                        ctx = tool_context(session, registry, OFFICER, lang=lang, page=page)
                        world = world_of(ctx)
                        question = mask_text(q["question"]).text
                        _LAST_SECONDS.clear()
                        started = time.monotonic()
                        result = answer(
                            ctx,
                            question,
                            history=[],
                            model=model if engine == "ai" else None,
                            model_unavailable="eval_rules_only" if engine == "fallback" else None,
                            limits=limits,
                            emit=lambda *_: None,
                            cancel=threading.Event(),
                        )
                        wall = time.monotonic() - started
                        # Replayed turns report the latency measured when they were recorded.
                        model_seconds = sum(_LAST_SECONDS)
                        seconds = wall if engine == "fallback" else max(wall, model_seconds)
                        row = {
                            "id": q["id"],
                            "lang": q["lang"],
                            "category": q["category"],
                            "question": q["question"],
                            "expect_kind": q["expect"]["kind"],
                            "engine": result.engine,
                            "model": result.model,
                            "fallback_reason": result.fallback_reason,
                            "seconds": round(seconds, 2),
                            "answer": result.content,
                            "citations": [c.model_dump() for c in result.citations],
                            "steps": [s["tool"] for s in result.steps],
                            "planned": getattr(result, "planned", []),
                            "intent": result.intent,
                            "flags": result.flags,
                            "judge": judge(q, result, world),
                        }
                        if engine == "ai":
                            row["tool_outputs"] = tool_outputs(model.transcript)
                        results[engine].append(row)
                        mark = "ok " if row["judge"]["correct"] else "MISS"
                        line = (
                            f"[{engine}] {mark} {q['id']} {row['seconds']:>6.1f}s {row['engine']}"
                        )
                        print(line, flush=True)
    finally:
        if used_gpu:
            stop_model(model_name)

    summary = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "set": args.set,
        "questions": len(questions),
        "questions_sha256": checksum,
        "providers": args.providers,
        "model": model_name,
        "prompt_version": prompts.PROMPT_VERSION,
        "limits": {"max_steps": limits.max_steps, "time_budget_s": limits.time_budget_s},
        "cache": {"hits": model.hits, "misses": model.misses},
        "engines": {e: summarise(rows) for e, rows in results.items()},
    }
    name = f"assistant_{args.set}"
    if args.set not in FROZEN:
        name += f"_{args.providers}"
    if model_name != MODEL:
        name += "_" + re.sub(r"[^a-z0-9]+", "_", model_name.lower()).strip("_")
    if args.tag:
        name += f"_{args.tag}"
    if args.only or (args.engine != "both" and model_name == MODEL):
        name += "_partial"
    out = Path(args.out_dir) if args.out_dir else OUT
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    (out / f"{name}.json").write_text(text, "utf-8")
    if name == f"assistant_{LATEST_HELD_OUT}" and not args.out_dir:
        (OUT / "assistant.json").write_text(text, "utf-8")  # the summary the module's API serves
    (out / f"{name}_answers.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1) + "\n", "utf-8"
    )
    random.seed(7)
    print(json.dumps(summary["engines"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
