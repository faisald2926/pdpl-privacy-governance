r"""Frontier reference: a cloud frontier model scored on Discovery's frozen sets, offline.

Why: the team asks what a much larger model would reach on exactly our tasks. Athar cannot run
one locally, so a frontier cloud model (Claude, run as Claude Code subagents) stands in as a
*reference upper bound*. It is not a deployable configuration: Athar sends no data to the cloud.

Protocol (docs/evaluation-frontier.md):

1. `export`: the harness's own code paths run with a recording labeler that answers nothing.
   Every request a scan would send (the system prompt, a batch of at most 10 columns of one table
   with masked samples, the batch's JSON schema) is written, without any label, to prompt files
   outside the repository (`<FRONTIER_DIR>\prompts\<task>`). Requests are shuffled with a fixed
   seed and get opaque ids; the manifest (id -> cache key, column names) stays beside them and is
   never given to an answerer.
2. Answerer agents, each allowed to read only its one prompt file, write one raw JSON answer per
   request to `<FRONTIER_DIR>\answers\<task>\<id>.json`.
3. `import`: each answer is checked the way the provider checks a local model's (a JSON object,
   then `parse_response`) and stored in the harness cache under the model name
   `frontier-reference`; a missing or malformed answer is stored as invalid, so it counts as
   wrong exactly as for a local model. A copy goes to `ml/eval/frontier_answers/` (committed:
   unlike a local model at temperature 0, the frontier answers cannot be regenerated).
4. `score`: offline, with the unchanged scorer: the model alone (`diagnostics.model_alone`, what
   `diagnose` runs) and rules + model (`runner.score`, what `run` runs) with a calibration fitted
   on the same dev sets as the fine-tuned models (`fit.fit_model`; saved beside the results,
   never into the product's calibrators). Comparisons use the committed rows of the local models.

Adding a set later (e.g. `public_real_test` once it is in `datasets.ALL_SETS`) is
`export --set <name>`, answering the new files, `import`, `score --test <name>`.
"""

from __future__ import annotations

import json
import os
import random
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.ai.calibration import DefaultCalibrator, IsotonicCalibrator
from app.core.ai.providers import AiInvalidOutputError
from app.modules.discovery.ai.calibration import slug
from app.modules.discovery.ai.hybrid import is_given_name
from app.modules.discovery.ai.producer import CATEGORY_POLICY
from app.modules.discovery.ai.prompt import (
    PROMPT_VERSION,
    ColumnAiLabel,
    ColumnInput,
    TableContext,
    build_messages,
    parse_response,
    prompt_hash,
    response_schema,
)
from discovery_eval import diagnostics as diag
from discovery_eval import metrics as m
from discovery_eval.datasets import load, verify_gold_checksums
from discovery_eval.fit import fit_model
from discovery_eval.llm import LLM_CACHE, CachingLabeler, CallLog
from discovery_eval.runner import Approach, decide, score

FRONTIER_MODEL = "frontier-reference"
FRONTIER_LABEL = "Frontier cloud model (size not published)"
FRONTIER_DIR = Path(os.environ.get("MIZAN_FRONTIER_DIR", r"S:\mizan-ft-cache\frontier"))
REPO = Path(__file__).resolve().parents[3]
ARCHIVE_DIR = REPO / "ml" / "eval" / "frontier_answers"
DISCOVERY_RESULTS = REPO / "backend" / "app" / "modules" / "discovery" / "eval_results"
RESULTS_DIR = DISCOVERY_RESULTS / "frontier"
TASK = "discovery"
SEED = 20261128

DEFAULT_TEST = ("gold_test", "shifa_clinic", "masar_fintech")
DEFAULT_DEV = ("gold_dev", "qafila_logistics")  # the fine-tuned models' dev sets (splits.json)

# The local models already measured with this harness (committed rows), in scale order.
LOCAL_MODELS: dict[str, dict[str, str]] = {
    "mizan-qwen3-ft:4b-q4km": {"label": "Qwen3-4B fine-tuned", "class": "4B fine-tuned"},
    "qwen3:8b": {"label": "Qwen3-8B (off the shelf)", "class": "7-8B base"},
    "allam-base:7b-q4km": {"label": "ALLaM-7B base control", "class": "7-8B base"},
    "iKhalid/ALLaM:7b": {"label": "ALLaM-7B (iKhalid Q4_0)", "class": "7-8B base"},
    "mizan-allam-ft:7b-q4km": {"label": "ALLaM-7B fine-tuned", "class": "7-8B fine-tuned"},
}
SHIPPED = "mizan-qwen3-ft:4b-q4km"  # the default classifier model since Phase 5b
ALL_MODELS = {**LOCAL_MODELS, FRONTIER_MODEL: {"label": FRONTIER_LABEL, "class": "frontier"}}
SUMMARY = (
    "pdpl_accuracy",
    "sensitive_recall",
    "personal_or_sensitive_recall",
    "over_flag_rate",
    "under_flag_rate",
    "type_accuracy",
    "ndmo_accuracy",
    "review_share",
)


# ---------------------------------------------------------------------- prompt packs (generic)
@dataclass
class Request:
    """One model request as the product would send it, plus manifest-only metadata."""

    key: str  # the harness cache key of this request
    system: str
    user: str
    schema: dict[str, Any]
    meta: dict[str, Any] = field(default_factory=dict)  # manifest only, never in a prompt file


def prompt_dir(task: str) -> Path:
    return FRONTIER_DIR / "prompts" / task


def answer_dir(task: str) -> Path:
    return FRONTIER_DIR / "answers" / task


def manifest_path(task: str) -> Path:
    return FRONTIER_DIR / "manifests" / f"{task}.json"


def _schema_block(schema: dict[str, Any]) -> list[str]:
    return ["~~~~json", json.dumps(schema, ensure_ascii=False, separators=(",", ":")), "~~~~"]


def _render(
    file_name: str, system: str, items: Sequence[tuple[str, Request]], answers: Path
) -> str:
    shared = all(req.schema == items[0][1].schema for _, req in items)
    out = [
        f"# Model requests: {file_name} ({len(items)} requests)",
        "",
        "Each request below is one independent call to the model: the SYSTEM message (the same "
        "for every request) followed by that request's USER message. The answer to a request is "
        "one JSON object that is valid against the response JSON schema, and nothing else.",
        "",
        "## SYSTEM message",
        "",
        "~~~~text",
        system,
        "~~~~",
    ]
    if shared:
        out += [
            "",
            "## Response JSON schema (the same for every request)",
            "",
            *_schema_block(items[0][1].schema),
        ]
    for rid, req in items:
        out += [
            "",
            f"## Request {rid}",
            "",
            f"Answer file: {answers / f'{rid}.json'}",
            "",
            "### USER message",
            "",
            "~~~~text",
            req.user,
            "~~~~",
        ]
        if not shared:
            out += ["", "### Response JSON schema", "", *_schema_block(req.schema)]
    return "\n".join(out) + "\n"


def write_pack(
    task: str,
    requests: Iterable[Request],
    *,
    per_file: int,
    prefix: str,
    seed: int = SEED,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Shuffle the requests (fixed seed), give them opaque ids, write the prompt files and the
    manifest. Prompt files hold the system prompt, user prompts and schemas only."""
    order = sorted(requests, key=lambda r: r.key)
    random.Random(seed).shuffle(order)  # noqa: S311 - a reproducible order, not security
    systems = sorted({r.system for r in order})
    if len(systems) != 1:
        raise ValueError(f"{task}: expected one system prompt, found {len(systems)}")
    pdir, adir = prompt_dir(task), answer_dir(task)
    pdir.mkdir(parents=True, exist_ok=True)
    adir.mkdir(parents=True, exist_ok=True)
    for old in pdir.glob("*.md"):
        old.unlink()
    manifest: dict[str, Any] = {
        "task": task,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seed": seed,
        "per_file": per_file,
        "requests_total": len(order),
        "files": {},
        "requests": {},
        **(extra or {}),
    }
    chunks = [order[i : i + per_file] for i in range(0, len(order), per_file)]
    n = 0
    for index, chunk in enumerate(chunks, start=1):
        name = f"{task}_{index:02d}.md"
        items = []
        for req in chunk:
            n += 1
            rid = f"{prefix}{n:04d}"
            items.append((rid, req))
            manifest["requests"][rid] = {"key": req.key, "file": name, **req.meta}
        text = _render(name, systems[0], items, adir)
        (pdir / name).write_text(text, encoding="utf-8", newline="\n")
        manifest["files"][name] = [rid for rid, _ in items]
    path = manifest_path(task)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def load_manifest(task: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(manifest_path(task).read_text(encoding="utf-8"))
    return data


def read_answer(task: str, rid: str) -> str | None:
    """The answer text as the agent wrote it (a byte-order mark is a file-transport detail)."""
    path = answer_dir(task) / f"{rid}.json"
    return path.read_text(encoding="utf-8-sig") if path.is_file() else None


def write_archive(name: str, lines: Sequence[dict[str, Any]]) -> Path:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    path = ARCHIVE_DIR / f"{name}.jsonl"
    text = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in lines)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    path.write_bytes(text.encode("utf-8"))  # LF on every platform


# ---------------------------------------------------------------------- Discovery: export
class RecordingLabeler:
    """Stands in for `CachingLabeler`: records each request the harness would send (exactly the
    product's messages and schema) and answers none of them. It raises an invalid-output error,
    which keeps the hybrid pass asking every planned batch (an unavailable error would stop it
    after three)."""

    def __init__(self) -> None:
        self.log = CallLog()
        self.requests: dict[str, Request] = {}
        self.use = ""

    @property
    def model(self) -> str:
        return FRONTIER_MODEL

    def label(self, table: TableContext, columns: Sequence[ColumnInput]) -> list[ColumnAiLabel]:
        messages = build_messages(table, columns, is_name=is_given_name)
        schema = response_schema(columns)
        key = prompt_hash(messages, schema)
        req = self.requests.get(key)
        if req is None:
            meta = {"table": table.qualified, "columns": [c.name for c in columns], "uses": []}
            req = Request(key, messages[0]["content"], messages[1]["content"], schema, meta)
            self.requests[key] = req
        if self.use not in req.meta["uses"]:
            req.meta["uses"].append(self.use)
        raise AiInvalidOutputError("frontier_export_only")


def collect_discovery(
    sets: Sequence[str], dev_sets: Sequence[str] = (), *, alone_only: bool = False
) -> list[Request]:
    """The requests of `run` (selective) and `diagnose` (every scored column) on `sets`, and of
    `fit` (selective only) on `dev_sets`. `alone_only`: the `diagnose` requests only."""
    recorder = RecordingLabeler()
    approach = Approach(f"rules+llm:{FRONTIER_MODEL}")
    for name in [*sets, *dev_sets]:
        ds = load(name)
        if not alone_only:
            recorder.use = f"{name}:selective"
            decide(approach, ds, recorder)  # type: ignore[arg-type] - duck-typed labeler
        if name in sets:
            recorder.use = f"{name}:alone"
            diag.model_alone(ds, recorder)  # type: ignore[arg-type]
    return list(recorder.requests.values())


def check_against(requests: Sequence[Request], cache_dir: Path) -> dict[str, int]:
    """How many exported requests a local model's cache already holds (same prompt hash): a check
    that the export is byte-for-byte what the local models were sent."""
    found = sum((cache_dir / f"{r.key}.json").is_file() for r in requests)
    return {"requests": len(requests), "in_cache": found}


def export_discovery(
    sets: Sequence[str],
    dev_sets: Sequence[str],
    *,
    per_file: int,
    task: str = TASK,
    model: str = FRONTIER_MODEL,
    alone_only: bool = False,
) -> dict[str, Any]:
    """Write the prompt pack. A later round (new sets) uses its own `task` name, so the
    answered pack and its manifest stay untouched. `model`: the cache name the answers will be
    imported under (another reference model gets its own, e.g. `claude-fable-reference`)."""
    verify_gold_checksums()
    requests = collect_discovery(sets, dev_sets, alone_only=alone_only)
    if task != TASK:  # a later round asks only what no earlier round of this model answered
        done = LLM_CACHE / slug(model)
        requests = [r for r in requests if not (done / f"{r.key}.json").is_file()]
    extra = {"sets": list(sets), "dev_sets": list(dev_sets), "prompt_version": PROMPT_VERSION}
    if model != FRONTIER_MODEL or alone_only:
        extra |= {"model": model, "alone_only": alone_only}
    return write_pack(
        task,
        requests,
        per_file=per_file,
        prefix="d" if task == TASK else f"{task}-",
        extra=extra,
    )


# ---------------------------------------------------------------------- Discovery: import
def check_answer(text: str | None, column_names: Sequence[str]) -> tuple[str | None, int]:
    """(error, columns answered) for one answer, judged as the provider and labeler judge a
    local model's: a JSON object, then `parse_response`; nothing is repaired."""
    if text is None:
        return "ai_no_answer", 0
    try:
        raw = json.loads(text)
    except ValueError:
        return "ai_invalid_output", 0
    if not isinstance(raw, dict):
        return "ai_invalid_output", 0
    columns = [ColumnInput(name=n) for n in column_names]
    labels = parse_response(json.dumps(raw, ensure_ascii=False), columns)
    if not labels:
        return "ai_invalid_output", 0
    return None, len(labels)


def cache_entry(
    text: str | None, error: str | None, rid: str, model: str = FRONTIER_MODEL
) -> dict[str, Any]:
    return {
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "response": text,
        "error": error,
        "latency_s": None,  # not comparable with a local GPU: see docs/evaluation-frontier.md
        "prompt_tokens": None,
        "answer_tokens": None,
        "done_reason": None,
        "frontier_request": rid,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def _store(key: str, entry: dict[str, Any], model: str = FRONTIER_MODEL) -> None:
    path = LLM_CACHE / slug(model) / f"{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")


def import_discovery(task: str = TASK, model: str = FRONTIER_MODEL) -> dict[str, Any]:
    """Store the answers under `model` (default `frontier-reference`); another model's archive
    lines carry its name, so `restore` puts them back in that model's cache."""
    manifest = load_manifest(task)
    tag = {"model": model} if model != FRONTIER_MODEL else {}
    archive: list[dict[str, Any]] = []
    report: dict[str, Any] = {
        **tag,
        "requests": 0,
        "valid": 0,
        "malformed": 0,
        "missing": 0,
        "columns_requested": 0,
        "columns_answered": 0,
        "malformed_ids": [],
        "missing_ids": [],
        "partial_ids": [],
    }
    for rid, info in sorted(manifest["requests"].items()):
        text = read_answer(task, rid)
        error, answered = check_answer(text, info["columns"])
        _store(info["key"], cache_entry(text, error, rid, model), model)
        archive.append({"id": rid, "key": info["key"], "response": text, "error": error, **tag})
        report["requests"] += 1
        report["columns_requested"] += len(info["columns"])
        report["columns_answered"] += answered
        if error == "ai_no_answer":
            report["missing"] += 1
            report["missing_ids"].append(rid)
        elif error:
            report["malformed"] += 1
            report["malformed_ids"].append(rid)
        else:
            report["valid"] += 1
            if answered < len(info["columns"]):
                report["partial_ids"].append(rid)
    write_archive(task, archive)
    report["imported_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    report["exported_at"] = manifest["exported_at"]
    report["files"] = len(manifest["files"])
    write_json(RESULTS_DIR / f"import_{task}.json", report)
    return report


def restore_discovery() -> int:
    """Rebuild the (gitignored) harness cache from the committed archives, each answer under
    the model that gave it (`frontier-reference` unless the line names another)."""
    n = 0
    for path in sorted(ARCHIVE_DIR.glob(f"{TASK}*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            model = item.get("model", FRONTIER_MODEL)
            entry = cache_entry(item["response"], item["error"], item["id"], model)
            _store(item["key"], entry, model)
            n += 1
    return n


# ---------------------------------------------------------------------- Discovery: score
def _drop_latency(stats: dict[str, Any]) -> dict[str, Any]:
    out = dict(stats)
    for k in ("latency_mean_s", "latency_p50_s", "latency_p95_s", "model_seconds"):
        if k in out:
            out[k] = None
    return out


def _rows(block: dict[str, Any]) -> list[m.Row]:
    return [m.Row.from_dict(r) for r in block["rows"]]


def _pooled(blocks: dict[str, dict[str, Any]], sets: Sequence[str]) -> list[m.Row]:
    rows = []
    for name in sets:
        for r in blocks[name]["rows"]:
            rows.append(m.Row.from_dict({**r, "key": f"{name}/{r['key']}"}))
    return rows


def _summary(rows: Sequence[m.Row]) -> dict[str, Any]:
    point = m.point(rows)
    ci = m.bootstrap_ci(rows)
    counts = m.counts(rows)
    return {
        "columns": len(rows),
        "metrics": {k: (round(point[k], 4) if point[k] is not None else None) for k in SUMMARY},
        "ci": {k: ci[k] for k in SUMMARY},
        "counts": {k: counts[k] for k in SUMMARY},
        "miss_counts": m.miss_counts(rows),
    }


def _delta(ours: Sequence[m.Row], theirs: Sequence[m.Row]) -> dict[str, Any]:
    full = m.paired_delta(ours, theirs, m.resamples(len(ours)))
    return {k: full[k] for k in SUMMARY}


def _local_blocks(sets: Sequence[str]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Committed rows: rules, rules + each local model, each local model alone."""
    rules = json.loads((DISCOVERY_RESULTS / "rules.json").read_text(encoding="utf-8"))["datasets"]
    run: dict[str, Any] = {}
    for model in LOCAL_MODELS:
        path = DISCOVERY_RESULTS / f"rules_llm_{slug(model)}.json"
        run[model] = json.loads(path.read_text(encoding="utf-8"))["datasets"]
    alone_path = DISCOVERY_RESULTS / "diagnostics" / "model_alone.json"
    alone = json.loads(alone_path.read_text(encoding="utf-8"))["models"]
    if any(s not in rules for s in sets):
        raise KeyError(f"rules-only results missing for {[s for s in sets if s not in rules]}")
    # A new set may not have every local model yet: compare with the models that have it.
    for src in (run, alone):
        for model in [mdl for mdl in src if any(s not in src[mdl] for s in sets)]:
            print(f"note: {model} has no committed rows for every set; left out", flush=True)
            del src[model]
    return (
        rules,
        {k: v for k, v in run.items() if k in LOCAL_MODELS},
        {k: v for k, v in alone.items() if k in LOCAL_MODELS},
    )


def _under_flags(rows: Sequence[m.Row], set_name: str) -> list[dict[str, Any]]:
    return [
        {
            "set": set_name,
            "key": r.key,
            "gold": {"type": r.gold_type, "pdpl": r.gold_pdpl},
            "pred": {"type": r.type, "pdpl": r.pdpl},
            "ai": {"type": r.ai_type, "pdpl": r.ai_pdpl, "rationale": r.ai_rationale},
        }
        for r in rows
        if m.RANK[r.pdpl] < m.RANK[r.gold_pdpl]
    ]


def score_discovery(test_sets: Sequence[str], dev_sets: Sequence[str]) -> dict[str, Any]:
    verify_gold_checksums()
    labeler = CachingLabeler(FRONTIER_MODEL, offline=True)
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    tests = {name: load(name) for name in test_sets}

    # 1. The model alone: what `diagnose` runs (every scored column, no rules).
    alone: dict[str, Any] = {}
    for name, ds in tests.items():
        rows, stats = diag.model_alone(ds, labeler)
        stats = {**_drop_latency(stats), "cache_misses": labeler.log.unavailable}
        alone[name] = diag.block(rows, {"ai": stats})
        print(f"alone {name}: {_line(alone[name]['metrics'])}; {stats}", flush=True)

    # 2. Calibration, AI strength and category policy chosen on dev only (the fine-tuned
    #    models' dev sets), exactly as `fit` does, but saved beside the results.
    dev = [load(n) for n in dev_sets]
    labeler.log.reset()
    calibration = fit_model(FRONTIER_MODEL, dev, labeler, save=False)
    write_json(RESULTS_DIR / "calibrator.json", calibration.model_dump())
    print(
        f"fit on {list(dev_sets)}: strength {calibration.ai_strength}, policy "
        f"{calibration.category_policy}",
        flush=True,
    )

    # 3. Rules + model: what `run` runs, with that calibration (and, as a sensitivity check,
    #    uncalibrated: what `run` gives a model without an artifact).
    rules, local_run, local_alone = _local_blocks(test_sets)
    approach = Approach(f"rules+llm:{FRONTIER_MODEL}")
    variants = {
        "calibrated_on_dev": {
            "strength": calibration.ai_strength,
            "calibrator": IsotonicCalibrator(calibration.isotonic()),
            "policy": calibration.category_policy,
            "agreement_band": None,
        },
        "uncalibrated": {
            "strength": 0.5,
            "calibrator": DefaultCalibrator(),
            "policy": CATEGORY_POLICY,
            "agreement_band": None,
        },
    }
    runs: dict[str, dict[str, Any]] = {}
    for variant, options in variants.items():
        runs[variant] = {}
        for name, ds in tests.items():
            block = score(approach, ds, labeler, **options)
            block["ai"] = _drop_latency(block["ai"])
            block["delta_vs_rules"] = m.paired_delta(
                _rows(block), _rows(rules[name]), m.resamples(block["columns"])
            )
            runs[variant][name] = block
            print(f"rules+frontier ({variant}) {name}: {_line(block['metrics'])}", flush=True)

    meta = {
        "model": FRONTIER_MODEL,
        "label": FRONTIER_LABEL,
        "prompt_version": PROMPT_VERSION,
        "generated_at": started,
        "test_sets": list(test_sets),
        "dev_sets": list(dev_sets),
    }
    write_json(
        RESULTS_DIR / "model_alone.json",
        {**meta, "protocol": "as `diagnose` (diagnostics.model_alone)", "datasets": alone},
    )
    write_json(
        RESULTS_DIR / "rules_llm_frontier_reference.json",
        {
            **meta,
            "approach": f"rules+llm:{FRONTIER_MODEL}",
            "mode": "selective",
            "protocol": "as `run` (runner.score); calibration fitted on dev_sets (calibrator.json)",
            "datasets": runs["calibrated_on_dev"],
            "uncalibrated": {k: _strip_rows(v) for k, v in runs["uncalibrated"].items()},
        },
    )
    comparison = compare(test_sets, alone, runs["calibrated_on_dev"], rules, local_run, local_alone)
    comparison["meta"] = {**meta, "calibration": calibration.selection.get("chosen")}
    comparison["uncalibrated_rules_plus_frontier"] = {
        name: _summary(_rows(block)) for name, block in runs["uncalibrated"].items()
    }
    write_json(RESULTS_DIR / "comparison.json", comparison)
    return comparison


def _strip_rows(block: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in block.items() if k not in ("rows", "misses")}


def _line(metrics: dict[str, Any]) -> str:
    keys = ("pdpl_accuracy", "sensitive_recall", "over_flag_rate", "under_flag_rate")
    return ", ".join(f"{k}={metrics[k]:.3f}" for k in keys if metrics.get(k) is not None)


def compare(
    sets: Sequence[str],
    alone: dict[str, Any],
    run: dict[str, Any],
    rules: dict[str, Any],
    local_run: dict[str, Any],
    local_alone: dict[str, Any],
) -> dict[str, Any]:
    """Summaries (per set and pooled), paired deltas against every local model, headroom over
    the best local model, and the frontier's under-flags."""
    scopes = [*sets, "pooled"]

    def rows_of(blocks: dict[str, Any], scope: str) -> list[m.Row]:
        return _pooled(blocks, sets) if scope == "pooled" else _rows(blocks[scope])

    groups: dict[str, dict[str, dict[str, Any]]] = {
        "model_alone": {**local_alone, FRONTIER_MODEL: alone},
        "rules_plus_model": {**local_run, FRONTIER_MODEL: run},
    }
    out: dict[str, Any] = {"sets": list(sets), "models": ALL_MODELS}
    out["rules"] = {s: _summary(rows_of(rules, s)) for s in scopes}
    for kind, by_model in groups.items():
        out[kind] = {
            model: {s: _summary(rows_of(blocks, s)) for s in scopes}
            for model, blocks in by_model.items()
        }
        paired: dict[str, Any] = {}
        for model, blocks in by_model.items():
            if model == FRONTIER_MODEL:
                continue
            paired[model] = {
                s: _delta(rows_of(by_model[FRONTIER_MODEL], s), rows_of(blocks, s)) for s in scopes
            }
        out[f"{kind}_frontier_vs"] = paired
        headroom = {}
        for s in scopes:
            best = max(
                (mdl for mdl in by_model if mdl != FRONTIER_MODEL),
                key=lambda mdl, s=s: out[kind][mdl][s]["metrics"]["pdpl_accuracy"] or 0.0,
            )
            headroom[s] = {
                "best_local": best,
                "best_local_pdpl_accuracy": out[kind][best][s]["metrics"]["pdpl_accuracy"],
                "frontier_pdpl_accuracy": out[kind][FRONTIER_MODEL][s]["metrics"]["pdpl_accuracy"],
                "delta": paired[best][s]["pdpl_accuracy"],
                "delta_vs_shipped_default": (paired.get(SHIPPED) or {})
                .get(s, {})
                .get("pdpl_accuracy"),
            }
        out[f"{kind}_headroom"] = headroom
    out["rules_plus_frontier_vs_rules"] = {
        s: _delta(rows_of(run, s), rows_of(rules, s)) for s in scopes
    }
    out["rules_plus_frontier_vs_frontier_alone"] = {
        s: _delta(rows_of(run, s), rows_of(alone, s)) for s in scopes
    }
    out["under_flags"] = {
        "frontier_alone": [u for s in sets for u in _under_flags(_rows(alone[s]), s)],
        "rules_plus_frontier": [u for s in sets for u in _under_flags(_rows(run[s]), s)],
        "rules": [u for s in sets for u in _under_flags(_rows(rules[s]), s)],
    }
    return out


# ---------------------------------------------------------------------- report helpers
def pct(value: float | None, ci: Sequence[float] | None = None) -> str:
    if value is None:
        return "n/a"
    text = f"{100 * value:.1f}%"
    if ci:
        text += f" [{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]"
    return text


def pts(delta: dict[str, Any] | None) -> str:
    if not delta:
        return "n/a"
    ci = delta.get("ci")
    text = f"{100 * delta['delta']:+.1f}"
    if ci:
        text += f" [{100 * ci[0]:+.1f}, {100 * ci[1]:+.1f}]"
    return f"**{text}** \\*" if delta.get("significant") else text


def markdown(comparison: dict[str, Any]) -> str:
    """The tables of docs/evaluation-frontier.md, printed from comparison.json."""
    sets = [*comparison["sets"], "pooled"]
    lines: list[str] = []
    cols = (
        "pdpl_accuracy",
        "type_accuracy",
        "sensitive_recall",
        "over_flag_rate",
        "under_flag_rate",
    )
    head = (
        "| Set | Approach | PDPL accuracy | Type accuracy | Sensitive recall | Over-flag "
        "| Under-flag |"
    )
    for kind, title in (("model_alone", "Model alone"), ("rules_plus_model", "Rules + model")):
        lines += ["", f"**{title}**", "", head, "|---|---|---|---|---|---|---|"]
        for s in sets:
            entries: list[tuple[str, dict[str, Any]]] = []
            if kind == "rules_plus_model":
                entries.append(("rules only", comparison["rules"][s]))
            entries += [
                (ALL_MODELS[mdl]["label"], comparison[kind][mdl][s])
                for mdl in ALL_MODELS
                if mdl in comparison[kind]
            ]
            for i, (label, summ) in enumerate(entries):
                cells = [pct(summ["metrics"][c], summ["ci"][c]) for c in cols]
                name = f"{s} ({summ['columns']})" if i == 0 else ""
                lines.append(f"| {name} | {label} | " + " | ".join(cells) + " |")
        lines += ["", f"Paired, frontier minus each local model ({title.lower()}), points:", ""]
        lines += ["| Against | " + " | ".join(sets) + " |", "|---|" + "---|" * len(sets)]
        for mdl, by_set in comparison[f"{kind}_frontier_vs"].items():
            cells = [pts(by_set[s]["pdpl_accuracy"]) for s in sets]
            lines.append(f"| {ALL_MODELS[mdl]['label']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)
