r"""Scaling study of Discovery's column classifier: what would a fine-tuned large model reach?

Question (docs/evaluation-scaling.md). Every point is a *model-alone* run
(`diagnostics.model_alone`, what `run_discovery.py diagnose` runs): every scored column of the
frozen test sets sent to the model with the shipped prompt (`discovery.classify_column/v1`), no
rules; the stated PDPL category is scored and a missing or malformed answer counts as wrong.

    cd backend
    uv run python ../ml/eval/scaling_study.py score --model claude-fable-reference  # cache only
    uv run python ../ml/eval/scaling_study.py fit       # scaling_study.json, no model calls
    # kept for a later run (the team skipped the cloud models on 2026-11-30):
    uv run python ../ml/eval/scaling_study.py show      # server metadata (no sign-in needed)
    uv run python ../ml/eval/scaling_study.py cloud [--model glm-5.3:cloud ...]  # signed in
    uv run python ../ml/eval/scaling_study.py restore   # caches from ml/eval/scaling_answers/

`fit` reads the committed model-alone files only (no GPU, network or cache) and writes
`scaling_study.json`. Its estimate is an **error-reduction transfer**: fine-tuning removed a
share r = 1 - err_ft / err_base of an untrained model's errors (measured at 4B, Qwen3, and 7B,
ALLaM); a model with zero-shot error e, fine-tuned the same way, is estimated at
1 - e * (1 - r). That assumes the share transfers to a stronger model: an assumption, not a
measurement. Intervals come from a bootstrap that resamples whole tables within each test set
(as `memorization_audit.py`), jointly for all models.

Kept for a later cloud run: `cloud` asks each model through the local Ollama server, which
forwards `:cloud` tags to ollama.com, with the same provider code, request body (temperature 0,
`think` off, the response JSON schema as `format`), cache and parser as the local models; a rate
limit or a server error is waited out and asked again (never cached); an answer, valid or not, is
cached and never asked again; nothing is repaired. With such points `fit` also fits zero-shot
error against total parameters, err(N) = E_inf + B * N^-alpha (untrained open-weight models of
known size; at least 4 points spanning 10x), and projects it through the same transfer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BACKEND = REPO / "backend"

# Same pinned hash seed as run_discovery.py (the harness's rows must not depend on the process).
if os.environ.get("PYTHONHASHSEED") != "0":
    env = {**os.environ, "PYTHONHASHSEED": "0"}
    raise SystemExit(subprocess.call([sys.executable, *sys.argv], env=env))  # noqa: S603

for _path in (str(BACKEND), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import memorization_audit as audit  # noqa: E402 - stdlib only; its table bootstrap is reused
from discovery_eval import metrics as m  # noqa: E402 - stdlib only

RESULTS = BACKEND / "app" / "modules" / "discovery" / "eval_results"
OUT_DIR = RESULTS / "scaling"
ALONE_OUT = OUT_DIR / "model_alone.json"
RUNS_OUT = OUT_DIR / "cloud_runs.json"
STUDY_OUT = OUT_DIR / "scaling_study.json"
ARCHIVE_DIR = HERE / "scaling_answers"
ANSWERS_ELSEWHERE = {  # answers archived by `run_frontier.py import`
    "frontier-reference": "ml/eval/frontier_answers/discovery.jsonl, discovery_p8.jsonl",
    "claude-fable-reference": "ml/eval/frontier_answers/discovery_fable.jsonl",
}
GOLD_TEST = REPO / "data" / "gold" / "public_gold_v1_test.jsonl"
REAL_TEST = REPO / "data" / "public" / "real" / "public_real_v1_test.jsonl"
REAL_TABLES = REPO / "data" / "public" / "real" / "tables.jsonl"

SEED = 20261130
RESAMPLES = 2000
SETS = ("gold_test", "shifa_clinic", "masar_fintech", "public_real_test")
POOLS: dict[str, tuple[str, ...]] = {
    "pooled_411": ("gold_test", "shifa_clinic", "masar_fintech"),
    "pooled_849": SETS,
}
SCOPES: dict[str, tuple[str, ...]] = {**{s: (s,) for s in SETS}, **POOLS}

# Model-alone results, in order: the first file holding a model is used for it (as the audit).
ALONE_FILES = (
    RESULTS / "phase8" / "final" / "diagnostics" / "model_alone.json",
    RESULTS / "diagnostics" / "model_alone.json",
    RESULTS / "frontier" / "phase8" / "model_alone.json",
    ALONE_OUT,
)

# ---------------------------------------------------------------------- the models
PARAMS_FETCHED = "2026-11-30"


@dataclass(frozen=True)
class Spec:
    label: str
    family: str
    access: str  # "local" (Q4 on our GPU), "cloud" (Ollama cloud), "closed" (no weights)
    fine_tuned: bool  # fine-tuned by this project
    total_b: float | None  # total parameters, billions (None: not published)
    active_b: float | None  # parameters active per token (dense: = total; None: not stated)
    source: str
    note: str = ""
    base: str | None = None  # a fine-tuned model's untrained control
    total_alt_b: float | None = None  # a conflicting total from another source
    precision: str = ""  # weights as run: local quantization, or what the cloud server reports
    server_total_b: float | None = None  # Ollama `/api/show` parameter_count (cloud_runs.json)


def _lib(name: str) -> str:
    return f"ollama.com/library/{name} (fetched {PARAMS_FETCHED})"


MODELS: dict[str, Spec] = {
    "qwen3-base:4b-q4km": Spec(
        "Qwen3-4B-Instruct-2507, untrained (base control)",
        "Qwen3",
        "local",
        False,
        4.0,
        4.0,
        "`ollama show qwen3-base:4b-q4km`: parameters 4.0B, Q4_K_M",
        precision="Q4_K_M",
    ),
    "mizan-qwen3-ft:4b-q4km": Spec(
        "Qwen3-4B fine-tuned (shipped)",
        "Qwen3",
        "local",
        True,
        4.0,
        4.0,
        "`ollama show mizan-qwen3-ft:4b-q4km`: parameters 4.0B, Q4_K_M",
        base="qwen3-base:4b-q4km",
        precision="Q4_K_M",
    ),
    "allam-base:7b-q4km": Spec(
        "ALLaM-7B-Instruct-preview, untrained (base control)",
        "ALLaM",
        "local",
        False,
        7.0,
        7.0,
        "`ollama show` of the fine-tuned export of the same architecture: 7.0B (the base "
        "export is no longer installed); docs/finetuning.md: 40.0M LoRA parameters = 0.57%",
        precision="Q4_K_M",
    ),
    "iKhalid/ALLaM:7b": Spec(
        "ALLaM-7B, community Q4_0 (iKhalid)",
        "ALLaM",
        "local",
        False,
        7.0,
        7.0,
        "`ollama show iKhalid/ALLaM:7b`: parameters 7.0B, Q4_0",
        note="the same weights as the base control, coarser quantization and its own template",
        precision="Q4_0",
    ),
    "mizan-allam-ft:7b-q4km": Spec(
        "ALLaM-7B fine-tuned",
        "ALLaM",
        "local",
        True,
        7.0,
        7.0,
        "`ollama show mizan-allam-ft:7b-q4km`: parameters 7.0B, Q4_K_M",
        base="allam-base:7b-q4km",
        precision="Q4_K_M",
    ),
    "qwen3:8b": Spec(
        "Qwen3-8B, off the shelf",
        "Qwen3",
        "local",
        False,
        8.2,
        8.2,
        "`ollama show qwen3:8b`: parameters 8.2B, Q4_K_M",
        precision="Q4_K_M",
    ),
    "nemotron-3-super:cloud": Spec(
        "Nemotron 3 Super",
        "Nemotron",
        "cloud",
        False,
        120.0,
        12.0,
        _lib("nemotron-3-super") + ": readme '12B active parameters and 120B parameters in total'",
        precision="NVFP4",
        server_total_b=120.0,
    ),
    "mimo-v2.6-flash:cloud": Spec(
        "MiMo-V2.6-Flash",
        "MiMo",
        "cloud",
        False,
        309.0,
        15.0,
        _lib("mimo-v2.6-flash") + ": size box '309B parameters'; readme '309B total parameters "
        "and 15B active per token'",
        note="the readme is headed MiMo-V2.6-Flash-RL",
        precision="FP8",
        server_total_b=309.0,
    ),
    "glm-5.3:cloud": Spec(
        "GLM-5.3",
        "GLM",
        "cloud",
        False,
        753.0,
        None,
        _lib("glm-5.3") + ": size box '753B parameters'",
        note="active parameters not stated on the page; the server reports the family "
        "glm_dsa_moe (a mixture of experts)",
        precision="FP8",
        server_total_b=753.33,
    ),
    "deepseek-v4.1-flash:cloud": Spec(
        "DeepSeek-V4.1-Flash",
        "DeepSeek",
        "cloud",
        False,
        763.0,
        16.0,
        _lib("deepseek-v4.1-flash") + ": size box '763B parameters'; readme 'MoE ... 552B "
        "backbone parameters', 8B active per token in prefill, 16B in decode",
        note="sources conflict on the total (763B size box and server, 552B backbone in the "
        "readme); active given as 8B (prefill) / 16B (decode), 16B used",
        total_alt_b=552.0,
        precision="FP8",
        server_total_b=763.21,
    ),
    "mistral-large-4:cloud": Spec(
        "Mistral Large 4",
        "Mistral",
        "cloud",
        False,
        1050.0,
        52.0,
        _lib("mistral-large-4") + ": size box and description '1.05T', 'activates 52B'; "
        "readme '1 trillion parameters', '49 billion of them active'",
        note="active parameters conflict (52B description, 49B readme); 52B used",
        precision="not reported",
        server_total_b=1050.0,
    ),
    "kimi-k3:cloud": Spec(
        "Kimi K3",
        "Kimi",
        "cloud",
        False,
        2810.0,
        None,
        _lib("kimi-k3") + ": size box '2.81T parameters'; readme '2.8T-parameter', '3T-class', "
        "'activates 16 out of 896 experts'",
        note="active parameters not stated (Kimi K3.1 Pro, with the same 16-of-896 routing, "
        "states 104B)",
        precision="MXFP4",
        server_total_b=2812.0,
    ),
    "kimi-k3.1-pro:cloud": Spec(
        "Kimi K3.1 Pro",
        "Kimi",
        "cloud",
        False,
        2810.0,
        104.0,
        _lib("kimi-k3.1-pro") + ": size box '2.81T parameters'; readme '2.8T-parameter MoE', "
        "'16 of 896 experts (104B active parameters)'",
        precision="MXFP4",
        server_total_b=2812.0,
    ),
    "frontier-reference": Spec(
        "Claude (claude-opus-5-5), frontier reference",
        "Claude",
        "closed",
        False,
        None,
        None,
        "size not published; answered by Claude Code subagents (docs/evaluation-frontier.md)",
        precision="not published",
    ),
    "claude-fable-reference": Spec(
        "Claude Fable, closed reference",
        "Claude",
        "closed",
        False,
        None,
        None,
        "size not published; answered by subagents from the `discovery_fable` prompt pack",
        precision="not published",
    ),
}
CLOUD_MODELS = tuple(k for k, v in MODELS.items() if v.access == "cloud")
CLOUD_SKIPPED = (
    "not run: the team chose to skip the Ollama cloud models (2026-11-30); the code, parameter "
    "counts and server metadata are kept for a later run"
)
FT_PAIRS = {"qwen3_4b": "mizan-qwen3-ft:4b-q4km", "allam_7b": "mizan-allam-ft:7b-q4km"}
SHIPPED = "mizan-qwen3-ft:4b-q4km"
REFERENCES = ("claude-fable-reference", "frontier-reference")  # closed, zero-shot
HEATMAP_MODELS = (
    "qwen3-base:4b-q4km",
    "mizan-qwen3-ft:4b-q4km",
    "allam-base:7b-q4km",
    "mizan-allam-ft:7b-q4km",
    "qwen3:8b",
    "frontier-reference",
    "claude-fable-reference",
)

# ---------------------------------------------------------------------- compute
GB_PER_B = 0.6  # 4-bit weights (Q4_K_M, about 4.8 bits per weight)
OVERHEAD_GB = 1.5  # context cache and runtime buffers for our requests (under ~6k tokens)
TIERS = (
    ("RTX 3070, this project (8 GB)", 8.0),
    ("24 GB (one RTX 4090 class card)", 24.0),
    ("48 GB (one RTX 6000 Ada class card)", 48.0),
    ("80 GB (one A100/H100 80 GB)", 80.0),
    ("8 x 80 GB (one 8-GPU server)", 640.0),
)
PRED_N = (14.0, 32.0, 70.0, 235.0, 1000.0)
MEMORY_SIZES = (4.0, 7.0, 14.0, 32.0, 70.0, 235.0, 1000.0)
CURVE_N = tuple(round(10 ** (k / 20), 3) for k in range(0, 71))  # 1B to 3.2T, log spaced


def memory_gb(total_b: float) -> float:
    return round(GB_PER_B * total_b + OVERHEAD_GB, 1)


def max_params_b(gb: float) -> float:
    return round((gb - OVERHEAD_GB) / GB_PER_B, 1)


def smallest_tier(total_b: float | None) -> str | None:
    if total_b is None:
        return None
    need = memory_gb(total_b)
    return next((name for name, gb in TIERS if need <= gb), "more than 8 x 80 GB")


# ---------------------------------------------------------------------- shared helpers
def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def shown(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:  # outside the repository
        return path.resolve().as_posix()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------------- cloud: ask and cache
class StopModel(Exception):  # noqa: N818 - control flow, not an error of the harness
    """Stop asking this model (rate limit not lifting, model gone, not signed in)."""


def _detail(last: dict[str, Any] | None) -> str:
    if not last:
        return ""
    return str(last.get("error") or last.get("raw") or "")[:240]


def _needs_signin(detail: str) -> bool:
    text = detail.lower()
    return "signed in" in text or "sign in" in text or "unauthorized" in text


_LIMIT_WORDS = (
    "limit",
    "rate",
    "too many",
    "quota",
    "429",
    "usage",
    "capacity",
    "overload",
    "busy",
)


def _is_limit(detail: str) -> bool:
    return any(word in detail.lower() for word in _LIMIT_WORDS)


class Patient:
    """A `CachingLabeler` that waits out rate limits, timeouts and server errors.

    A cached answer is read, never asked again; an answer (valid or not) is cached by the inner
    labeler exactly as for a local model. Only unavailability is retried, after a pause. When
    the pauses run out on a rate limit the model is stopped (its batches stay unasked and are
    asked on the next run); on a timeout or server error that batch is left unasked for now.
    A request rejected for another reason stops the model for a person to look at."""

    def __init__(self, inner: Any, waits: Sequence[float], pause: float) -> None:
        self.inner = inner
        self.waits = tuple(waits)
        self.pause = pause
        self.events: list[dict[str, Any]] = []
        self.log = inner.log

    @property
    def model(self) -> str:
        return str(self.inner.model)

    def label(self, table: Any, columns: Any) -> Any:
        from app.core.ai.providers import AiUnavailableError

        for attempt, wait in enumerate((*self.waits, None), start=1):
            fresh_before = self.inner.log.fresh
            try:
                out = self.inner.label(table, columns)
            except AiUnavailableError as exc:
                detail = _detail(self.inner.transport.last)
                self.events.append({"at": now(), "code": exc.code, "detail": detail})
                if _needs_signin(detail):
                    raise StopModel(f"not signed in: {detail}") from exc
                if exc.code == "ai_model_not_found":
                    raise StopModel(f"model not found: {detail}") from exc
                limited = _is_limit(detail)
                if exc.code == "ai_request_rejected" and not limited:
                    raise StopModel(f"request rejected: {detail}") from exc
                if wait is None:
                    if limited:
                        raise StopModel(f"rate limit after {attempt} tries: {detail}") from exc
                    raise
                print(f"   {exc.code} {detail!r}; waiting {wait:.0f} s", flush=True)
                time.sleep(wait)
                continue
            except Exception:
                if self.inner.log.fresh > fresh_before and self.pause:
                    time.sleep(self.pause)
                raise
            if self.inner.log.fresh > fresh_before and self.pause:
                time.sleep(self.pause)
            return out
        raise AssertionError("unreachable")


def _ollama(path: str, body: dict[str, Any], base_url: str, timeout: float) -> tuple[int, Any]:
    import httpx

    try:
        response = httpx.post(f"{base_url}{path}", json=body, timeout=timeout)
    except httpx.HTTPError as exc:
        return 0, {"error": f"{type(exc).__name__}: {exc}"}
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {"raw": response.text[:500]}


def preflight(model: str, base_url: str, timeout: float) -> dict[str, Any]:
    """`/api/show` (what the server reports about the model) and one tiny chat call with the
    harness's request options. Neither touches the cache or a test prompt."""
    show = server_info(model, base_url)
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply OK."}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0},
    }
    chat_status, chat = _ollama("/api/chat", body, base_url, timeout)
    reply = ((chat or {}).get("message") or {}).get("content") if isinstance(chat, dict) else None
    return {
        "checked_at": now(),
        "show": show,
        "chat_status": chat_status,
        "chat_reply": (reply or "")[:40] or None,
        "chat_error": _detail(chat) if chat_status != 200 else None,
    }


def server_info(model: str, base_url: str) -> dict[str, Any]:
    """What the Ollama server reports about a model (`/api/show`; no sign-in, no generation)."""
    status, show = _ollama("/api/show", {"model": model}, base_url, 60)
    if status != 200 or not isinstance(show, dict):
        return {"checked_at": now(), "status": status, "error": _detail(show)}
    info = show.get("model_info") or {}
    return {
        "checked_at": now(),
        "status": status,
        "details": show.get("details") or {},
        "parameter_count": {k: v for k, v in info.items() if k.endswith("parameter_count")},
        "capabilities": show.get("capabilities"),
    }


def cmd_show(args: argparse.Namespace) -> int:
    runs = json.loads(RUNS_OUT.read_text(encoding="utf-8")) if RUNS_OUT.is_file() else {}
    for model in args.model or CLOUD_MODELS:
        info = server_info(model, args.ollama)
        runs.setdefault(model, {"passes": []})["show"] = info
        print(model, json.dumps(info.get("details") or info.get("error"), ensure_ascii=False))
    write_json(RUNS_OUT, runs)
    return 0


def cmd_cloud(args: argparse.Namespace) -> int:
    from discovery_eval import diagnostics as diag
    from discovery_eval.datasets import load, verify_gold_checksums
    from discovery_eval.llm import CachingLabeler

    verify_gold_checksums()
    datasets = [load(n) for n in args.set]
    runs = json.loads(RUNS_OUT.read_text(encoding="utf-8")) if RUNS_OUT.is_file() else {}
    finished: list[str] = []
    for model in args.model:
        print(f"== {model}", flush=True)
        record = runs.setdefault(model, {"passes": []})
        check = preflight(model, args.ollama, args.timeout)
        record["preflight"] = check
        print(f"   preflight: {json.dumps(check, ensure_ascii=False)}", flush=True)
        if _needs_signin(str(check.get("chat_error") or "")):
            write_json(RUNS_OUT, runs)
            print("Not signed in to Ollama: run `ollama signin`, then run this again.")
            return 2
        if check["chat_status"] != 200:
            record["passes"].append({"at": now(), "stopped": f"preflight {check['chat_status']}"})
            print(f"   skipped: preflight failed ({check['chat_error']})", flush=True)
            write_json(RUNS_OUT, runs)
            continue
        inner = CachingLabeler(model, base_url=args.ollama, timeout_s=args.timeout)
        labeler = Patient(inner, args.waits, args.pause)
        started, stopped = now(), None
        stats_by_set: dict[str, Any] = {}
        try:
            for ds in datasets:
                print(f"   {ds.name} ...", flush=True)
                _, stats = diag.model_alone(ds, labeler)  # type: ignore[arg-type]
                stats_by_set[ds.name] = stats
                print(f"   {ds.name}: {stats}", flush=True)
        except StopModel as exc:
            stopped = str(exc)
            print(f"   stopped: {stopped}", flush=True)
        inner.transport.shutdown()
        record["passes"].append(
            {
                "started": started,
                "finished": now(),
                "stopped": stopped,
                "sets": stats_by_set,
                "waits": len(labeler.events),
                "events": labeler.events[-20:],
            }
        )
        write_json(RUNS_OUT, runs)
        if stopped is None:
            finished.append(model)
    if finished and not args.no_score:
        return score_models(finished, accept_missing=False)
    return 0


# ---------------------------------------------------------------------- score from the cache
class KeyRecorder:
    """Passes requests to an offline `CachingLabeler` and remembers each request's cache key."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.log = inner.log
        self.keys: list[str] = []

    @property
    def model(self) -> str:
        return str(self.inner.model)

    def label(self, table: Any, columns: Any) -> Any:
        key = self.inner._entry_path(table, columns).stem
        if key not in self.keys:
            self.keys.append(key)
        return self.inner.label(table, columns)


def score_models(models: Sequence[str], *, accept_missing: bool) -> int:
    from discovery_eval import diagnostics as diag
    from discovery_eval.datasets import load, verify_gold_checksums
    from discovery_eval.llm import LLM_CACHE, CachingLabeler

    from app.modules.discovery.ai.calibration import slug

    verify_gold_checksums()
    datasets = [load(n) for n in SETS]
    data = json.loads(ALONE_OUT.read_text(encoding="utf-8")) if ALONE_OUT.is_file() else {}
    data.setdefault("models", {})
    data.setdefault("runs", {})
    status = 0
    for model in models:
        labeler = KeyRecorder(CachingLabeler(model, offline=True))
        blocks: dict[str, Any] = {}
        missing = invalid = 0
        for ds in datasets:
            rows, stats = diag.model_alone(ds, labeler)  # type: ignore[arg-type]
            missing += labeler.log.unavailable
            invalid += labeler.log.invalid
            stats = {**stats, "cache_misses": labeler.log.unavailable}
            blocks[ds.name] = diag.block(rows, {"ai": stats})
        if missing and not accept_missing:
            print(f"{model}: {missing} requests not answered yet; not scored", flush=True)
            status = 1
            continue
        archive = None
        if model in CLOUD_MODELS:
            archive = ARCHIVE_DIR / f"{slug(model)}.jsonl"
            lines = []
            for key in labeler.keys:
                path = LLM_CACHE / slug(model) / f"{key}.json"
                if path.is_file():
                    entry = json.loads(path.read_text(encoding="utf-8"))
                    lines.append({"key": key, **entry})
            ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
            text = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in lines)
            archive.write_text(text, encoding="utf-8", newline="\n")
        data["models"][model] = blocks
        data["runs"][model] = {
            "scored_at": now(),
            "requests": len(labeler.keys),
            "invalid_answers": invalid,
            "unanswered_requests": missing,
            "answers": shown(archive) if archive else ANSWERS_ELSEWHERE.get(model),
        }
        acc = {s: b["metrics"]["pdpl_accuracy"] for s, b in blocks.items()}
        print(f"{model}: {len(labeler.keys)} requests, {invalid} invalid; {acc}", flush=True)
    data["protocol"] = (
        "every scored column sent to the model alone (batches of at most 10 columns of one "
        "table, the scan's prompt); the stated category, type and NDMO level are scored; a "
        "column without a valid answer counts as unknown/personal/confidential"
    )
    data["generated_at"] = now()
    write_json(ALONE_OUT, data)
    return status


def cmd_score(args: argparse.Namespace) -> int:
    return score_models(args.model, accept_missing=args.accept_missing)


def cmd_restore(_: argparse.Namespace) -> int:
    from discovery_eval.llm import LLM_CACHE

    from app.modules.discovery.ai.calibration import slug

    n = 0
    for path in sorted(ARCHIVE_DIR.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            key = item.pop("key")
            target = LLM_CACHE / slug(item["model"]) / f"{key}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(item, ensure_ascii=False, indent=1), encoding="utf-8")
            n += 1
    print(f"{n} cache entries restored")
    return 0


# ---------------------------------------------------------------------- fit: the data
@dataclass
class Measured:
    model: str
    path: Path
    rows: dict[str, list[dict[str, Any]]]  # set -> model-alone rows


def load_measured() -> dict[str, Measured]:
    out: dict[str, Measured] = {}
    for path in ALONE_FILES:
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        # A `diagnose` file holds several models; the frontier reference's own file holds one.
        found = data["models"] if "models" in data else {"frontier-reference": data["datasets"]}
        for model, blocks in found.items():
            if model in out or model not in MODELS:
                continue
            rows = {s: blocks[s]["rows"] for s in SETS if s in blocks}
            out[model] = Measured(model, path, rows)
    return out


@dataclass
class Unit:
    """One column, for the table bootstrap: its set, table and each model's correctness."""

    set: str
    cluster: str
    key: str
    vec: list[float]


def clusters(reference: Measured) -> dict[tuple[str, str], str]:
    """(set, column key) -> table, built exactly as the audit builds it."""
    real_groups = {t["table"]: t["group"] for t in audit.read_jsonl(REAL_TABLES)}
    rows = audit.build_rows(
        {s: {"rows": r} for s, r in reference.rows.items()},
        audit.read_jsonl(GOLD_TEST),
        audit.read_jsonl(REAL_TEST),
        real_groups,
    )
    return {(r.set, r.key): r.cluster for r in rows}


def units(
    measured: dict[str, Measured], models: Sequence[str], sets: Sequence[str], table: dict
) -> list[Unit]:
    ref = measured[models[0]]
    out = []
    for s in sets:
        keyed = {mdl: {r["key"]: r for r in measured[mdl].rows[s]} for mdl in models}
        for r in ref.rows[s]:
            vec = [float(keyed[mdl][r["key"]]["pdpl"] == r["gold_pdpl"]) for mdl in models]
            out.append(Unit(s, table[(s, r["key"])], r["key"], [*vec, 1.0]))
    return out


def has_all(meas: Measured, sets: Sequence[str]) -> bool:
    return all(s in meas.rows for s in sets)


def column_ci(correct: Sequence[float]) -> list[float]:
    """The harness's column-level bootstrap (metrics.resamples, seed 20261124, 2000), for
    comparison with the intervals in the other evaluation documents."""
    samples = m.resamples(len(correct))
    stats = sorted(sum(correct[i] for i in idx) / len(idx) for idx in samples)

    def pick(q: float) -> float:
        return stats[min(len(stats) - 1, max(0, round(q * (len(stats) - 1))))]

    return [round(pick(0.025), 4), round(pick(0.975), 4)]


# ---------------------------------------------------------------------- fit: the curve
A_MIN, A_MAX = 0.01, 3.0


def _solve(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float, float]:
    """Least squares y = E + B x with 0 <= E <= 1 and B >= 0: (sse, E, B)."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    b = sxy / sxx if sxx > 0 else 0.0
    e = my - b * mx
    if b < 0:
        b, e = 0.0, min(1.0, max(0.0, my))
    elif e < 0 or e > 1:
        e = 0.0 if e < 0 else 1.0
        sx2 = sum(x * x for x in xs)
        b = max(0.0, sum(x * (y - e) for x, y in zip(xs, ys, strict=True)) / sx2)
    sse = sum((y - e - b * x) ** 2 for x, y in zip(xs, ys, strict=True))
    return sse, e, b


def fit_power(ns: Sequence[float], errs: Sequence[float]) -> dict[str, float | bool]:
    """err(N) = E_inf + B * N^-alpha, least squares: a log grid over alpha, then golden-section
    refinement; E_inf and B solved in closed form for each alpha."""

    def sse(alpha: float) -> tuple[float, float, float]:
        return _solve([n**-alpha for n in ns], errs)

    grid = [A_MIN * (A_MAX / A_MIN) ** (k / 79) for k in range(80)]
    scores = [sse(a)[0] for a in grid]
    k = min(range(len(grid)), key=lambda i: (scores[i], grid[i]))
    lo, hi = grid[max(0, k - 1)], grid[min(len(grid) - 1, k + 1)]
    g = (math.sqrt(5) - 1) / 2
    c, d = hi - g * (hi - lo), lo + g * (hi - lo)
    for _ in range(40):
        if sse(c)[0] < sse(d)[0]:
            hi, d = d, c
            c = hi - g * (hi - lo)
        else:
            lo, c = c, d
            d = lo + g * (hi - lo)
    alpha = (lo + hi) / 2
    best, e, b = sse(alpha)
    if scores[k] < best:
        alpha, (best, e, b) = grid[k], sse(grid[k])
    return {
        "E_inf": e,
        "B": b,
        "alpha": alpha,
        "sse": best,
        "alpha_at_bound": alpha <= A_MIN * 1.01 or alpha >= A_MAX * 0.99,
        "e_inf_at_bound": e in (0.0, 1.0),
        "flat": b == 0.0,
    }


def err_at(fit: dict[str, Any], n: float) -> float:
    return min(1.0, max(0.0, fit["E_inf"] + fit["B"] * n ** -fit["alpha"]))


def log_linear(ns: Sequence[float], accs: Sequence[float]) -> float:
    """OLS slope of accuracy against log10(N): points of accuracy per tenfold parameters."""
    xs = [math.log10(n) for n in ns]
    mx, my = sum(xs) / len(xs), sum(accs) / len(accs)
    sxx = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, accs, strict=True)) / sxx


@dataclass(frozen=True)
class Variant:
    name: str
    description: str
    include: Callable[[str, Spec], bool]
    size: Callable[[str, Spec], float | None]


def _open_untrained(model: str, spec: Spec) -> bool:
    return spec.access in ("local", "cloud") and not spec.fine_tuned


VARIANTS = (
    Variant(
        "main",
        "every untrained open-weight model with a known total size; N = total parameters",
        _open_untrained,
        lambda _, s: s.total_b,
    ),
    Variant(
        "without_q4_0_duplicate",
        "as main, without iKhalid/ALLaM:7b (the base control's weights at Q4_0)",
        lambda mdl, s: _open_untrained(mdl, s) and mdl != "iKhalid/ALLaM:7b",
        lambda _, s: s.total_b,
    ),
    Variant(
        "deepseek_552b",
        "as main, with DeepSeek-V4.1-Flash at its readme's 552B backbone instead of 763B",
        _open_untrained,
        lambda _, s: s.total_alt_b or s.total_b,
    ),
    Variant(
        "active_parameters",
        "as main, N = parameters active per token (models with an unstated count left out)",
        lambda mdl, s: _open_untrained(mdl, s) and s.active_b is not None,
        lambda _, s: s.active_b,
    ),
    Variant(
        "cloud_only",
        "Ollama cloud models only (one serving path, no local 4-bit quantization)",
        lambda mdl, s: _open_untrained(mdl, s) and s.access == "cloud",
        lambda _, s: s.total_b,
    ),
)
MIN_POINTS, MIN_SPAN = 4, 10.0


def variant_points(variant: Variant, models: Sequence[str]) -> list[tuple[str, float]]:
    out = []
    for mdl in models:
        spec = MODELS[mdl]
        size = variant.size(mdl, spec)
        if variant.include(mdl, spec) and size:
            out.append((mdl, float(size)))
    return out


def _span(points: Sequence[tuple[str, float]]) -> float:
    sizes = [n for _, n in points]
    return max(sizes) / min(sizes) if sizes else 0.0


def fittable(points: Sequence[tuple[str, float]]) -> bool:
    sizes = [n for _, n in points]
    return len(points) >= MIN_POINTS and max(sizes) / min(sizes) >= MIN_SPAN


def ratios(err: dict[str, float]) -> dict[str, float]:
    out = {}
    for tag, ft in FT_PAIRS.items():
        base = MODELS[ft].base
        if ft in err and base in err and err[base] > 0:
            out[tag] = 1 - err[ft] / err[base]
    return out


def analyse(err: dict[str, float], models: Sequence[str], extra_n: Sequence[float]) -> dict:
    """Every statistic of one pool from its models' error rates (the full data or one
    bootstrap resample): flat name -> value."""
    out: dict[str, float] = {f"acc|{mdl}": 1 - err[mdl] for mdl in models}
    r = ratios(err)
    for tag, value in r.items():
        out[f"r|{tag}"] = value
    r_lo, r_hi = (min(r.values()), max(r.values())) if r else (None, None)
    for variant in VARIANTS:
        pts = variant_points(variant, models)
        if not fittable(pts):
            continue
        fit = fit_power([n for _, n in pts], [err[mdl] for mdl, _ in pts])
        v = variant.name
        for k in ("E_inf", "B", "alpha"):
            out[f"{v}|{k}"] = float(fit[k])
        out[f"{v}|acc_inf"] = 1 - float(fit["E_inf"])
        out[f"{v}|slope_per_decade"] = log_linear(
            [n for _, n in pts], [1 - err[m_] for m_, _ in pts]
        )
        grid = (*PRED_N, *extra_n, *(CURVE_N if v == "main" else ()))
        for n in grid:
            e = err_at(fit, n)
            out[f"{v}|zs|{n}"] = 1 - e
            if r_lo is not None:
                out[f"{v}|ft_lo|{n}"] = 1 - e * (1 - r_lo)
                out[f"{v}|ft_hi|{n}"] = 1 - e * (1 - r_hi)
    out.update(transfer(err, models, r))
    return out


def transfer(err: dict[str, float], models: Sequence[str], r: dict[str, float]) -> dict:
    """The error-reduction transfer estimate, 1 - e * (1 - r), for every untrained model
    (each measured r, the lower and higher, and their mean), and the references' headroom over
    the shipped model (accuracy difference, paired: the same columns)."""
    out: dict[str, float] = {}
    if r:
        r_lo, r_hi, r_mid = min(r.values()), max(r.values()), sum(r.values()) / len(r)
        for mdl in [mdl for mdl in models if not MODELS[mdl].fine_tuned]:
            e = err[mdl]
            for tag, value in r.items():
                out[f"xfer|{tag}|{mdl}"] = 1 - e * (1 - value)
            out[f"xfer_lo|{mdl}"] = 1 - e * (1 - r_lo)
            out[f"xfer_hi|{mdl}"] = 1 - e * (1 - r_hi)
            out[f"xfer_mid|{mdl}"] = 1 - e * (1 - r_mid)
    for ref in REFERENCES:
        if ref in err and SHIPPED in err:
            out[f"delta|{ref}|{SHIPPED}"] = err[SHIPPED] - err[ref]
    if all(ref in err for ref in REFERENCES):
        out[f"delta|{REFERENCES[0]}|{REFERENCES[1]}"] = err[REFERENCES[1]] - err[REFERENCES[0]]
    return out


def _r4(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def study() -> dict[str, Any]:  # noqa: PLR0915 - one report, written top to bottom
    measured = load_measured()
    reference = measured["qwen3-base:4b-q4km"]
    table = clusters(reference)
    tier_n = [max_params_b(gb) for _, gb in TIERS]

    # 1. Per model and scope: accuracy, table-bootstrap and column-bootstrap intervals.
    accuracy: dict[str, dict[str, Any]] = {mdl: {} for mdl in MODELS if mdl in measured}
    for scope, sets in SCOPES.items():
        models = [mdl for mdl in accuracy if has_all(measured[mdl], sets)]
        us = units(measured, models, sets, table)

        def stats(total: list[float], models: list[str] = models) -> dict[str, float | None]:
            return {mdl: total[i] / total[-1] for i, mdl in enumerate(models)}

        ci = audit.cluster_bootstrap(us, lambda u: u.vec, stats, resamples=RESAMPLES, seed=SEED)
        for i, mdl in enumerate(models):
            correct = [u.vec[i] for u in us]
            accuracy[mdl][scope] = {
                "columns": len(us),
                "tables": len({(u.set, u.cluster) for u in us}),
                "correct": int(sum(correct)),
                "accuracy": round(sum(correct) / len(us), 4),
                "ci_tables": ci.get(mdl),
                "ci_columns": column_ci(correct),
            }

    # 2. Per pool: fine-tuning ratios, fits (with bootstrap), projections.
    pools: dict[str, Any] = {}
    for pool, sets in POOLS.items():
        models = [mdl for mdl in accuracy if has_all(measured[mdl], sets)]
        us = units(measured, models, sets, table)
        n_cols = len(us)
        err = {mdl: 1 - sum(u.vec[i] for u in us) / n_cols for i, mdl in enumerate(models)}
        point = analyse(err, models, tier_n)

        def stats(total: list[float], models: list[str] = models) -> dict[str, float | None]:
            e = {mdl: 1 - total[i] / total[-1] for i, mdl in enumerate(models)}
            return analyse(e, models, tier_n)  # type: ignore[return-value]

        started = time.monotonic()
        ci = audit.cluster_bootstrap(us, lambda u: u.vec, stats, resamples=RESAMPLES, seed=SEED)
        print(f"{pool}: bootstrap {time.monotonic() - started:.0f} s", flush=True)

        def both(name: str, point: dict = point, ci: dict = ci) -> dict[str, Any]:
            return {"value": _r4(point.get(name)), "ci": ci.get(name)}

        r = {tag: both(f"r|{tag}") for tag in FT_PAIRS if f"r|{tag}" in point}
        r_vals = [point[f"r|{t}"] for t in r]
        block: dict[str, Any] = {
            "sets": list(sets),
            "columns": n_cols,
            "models": models,
            "fine_tuning_ratio": {
                tag: {
                    **r[tag],
                    "fine_tuned": FT_PAIRS[tag],
                    "base": MODELS[FT_PAIRS[tag]].base,
                    "err_base": _r4(err[MODELS[FT_PAIRS[tag]].base or ""]),
                    "err_fine_tuned": _r4(err[FT_PAIRS[tag]]),
                }
                for tag in r
            },
            "r_band": [_r4(min(r_vals)), _r4(max(r_vals))] if r_vals else None,
            "fits": {},
        }
        for variant in VARIANTS:
            pts = variant_points(variant, models)
            v = variant.name
            entry: dict[str, Any] = {
                "description": variant.description,
                "points": [
                    {"model": mdl, "n_b": n, "accuracy": _r4(1 - err[mdl])} for mdl, n in pts
                ],
            }
            if not fittable(pts):
                entry["status"] = (
                    f"not fitted: {len(pts)} points spanning {_span(pts):.1f}x in size; the "
                    f"fit needs at least {MIN_POINTS} points spanning at least {MIN_SPAN:.0f}x"
                )
                block["fits"][v] = entry
                continue
            fit = fit_power([n for _, n in pts], [err[mdl] for mdl, _ in pts])
            entry["status"] = "fitted"
            entry["params"] = {k: both(f"{v}|{k}") for k in ("E_inf", "B", "alpha")}
            entry["params"]["acc_inf"] = both(f"{v}|acc_inf")
            entry["sse"] = round(float(fit["sse"]), 6)
            entry["rmse_points"] = round(math.sqrt(float(fit["sse"]) / len(pts)), 4)
            entry["alpha_at_bound"] = bool(fit["alpha_at_bound"])
            entry["e_inf_at_bound"] = bool(fit["e_inf_at_bound"])
            entry["flat"] = bool(fit["flat"])
            entry["slope_per_decade"] = both(f"{v}|slope_per_decade")
            entry["residuals"] = {
                mdl: round((1 - err[mdl]) - (1 - err_at(fit, n)), 4) for mdl, n in pts
            }
            preds = {}
            for n in (*PRED_N, *tier_n):
                p = {"n_b": n, "zero_shot": both(f"{v}|zs|{n}")}
                if r_vals:
                    p["fine_tuned_band"] = [
                        _r4(point[f"{v}|ft_lo|{n}"]),
                        _r4(point[f"{v}|ft_hi|{n}"]),
                    ]
                    lo_ci, hi_ci = ci.get(f"{v}|ft_lo|{n}"), ci.get(f"{v}|ft_hi|{n}")
                    p["fine_tuned_95"] = [lo_ci[0], hi_ci[1]] if lo_ci and hi_ci else None
                p["memory_gb_4bit"] = memory_gb(n)
                p["smallest_tier"] = smallest_tier(n)
                preds[f"{n:g}"] = p
            entry["predictions"] = preds
            entry["at_tier_limits"] = [
                {"tier": name, "gb": gb, "max_total_b": max_params_b(gb), **preds[f"{n:g}"]}
                for (name, gb), n in zip(TIERS, tier_n, strict=True)
            ]
            if v == "main":
                entry["curve"] = {
                    "n_b": list(CURVE_N),
                    "zero_shot": [_r4(point[f"main|zs|{n}"]) for n in CURVE_N],
                    "zero_shot_95": [ci.get(f"main|zs|{n}") for n in CURVE_N],
                }
                if r_vals:
                    entry["curve"]["fine_tuned_low_r"] = [
                        _r4(point[f"main|ft_lo|{n}"]) for n in CURVE_N
                    ]
                    entry["curve"]["fine_tuned_high_r"] = [
                        _r4(point[f"main|ft_hi|{n}"]) for n in CURVE_N
                    ]
                    entry["curve"]["fine_tuned_95"] = [
                        [
                            (ci.get(f"main|ft_lo|{n}") or [None])[0],
                            (ci.get(f"main|ft_hi|{n}") or [None, None])[1],
                        ]
                        for n in CURVE_N
                    ]
            block["fits"][v] = entry
        if r_vals:
            r_lo_ci = min(r[tag]["ci"][0] for tag in r)
            r_hi_ci = max(r[tag]["ci"][1] for tag in r)
            estimates = {}
            for mdl in models:
                if f"xfer_lo|{mdl}" not in point:
                    continue
                e = err[mdl]
                estimates[mdl] = {
                    "zero_shot": _r4(1 - e),
                    "zero_shot_ci_tables": accuracy[mdl][pool]["ci_tables"],
                    "by_ratio": {tag: _r4(point[f"xfer|{tag}|{mdl}"]) for tag in r},
                    "low_r": _r4(point[f"xfer_lo|{mdl}"]),
                    "high_r": _r4(point[f"xfer_hi|{mdl}"]),
                    "central": _r4(point[f"xfer_mid|{mdl}"]),
                    "band_from_r_ci": [_r4(1 - e * (1 - r_lo_ci)), _r4(1 - e * (1 - r_hi_ci))],
                    "joint_95": (
                        [ci[f"xfer_lo|{mdl}"][0], ci[f"xfer_hi|{mdl}"][1]]
                        if ci.get(f"xfer_lo|{mdl}") and ci.get(f"xfer_hi|{mdl}")
                        else None
                    ),
                }
            best = max(estimates, key=lambda mdl: 1 - err[mdl]) if estimates else None
            block["transfer_estimate"] = {
                "formula": "1 - err_zero_shot * (1 - r)",
                "r_used": {tag: r[tag]["value"] for tag in r},
                "r_central": _r4(sum(r_vals) / len(r_vals)),
                "r_ci_ends": [r_lo_ci, r_hi_ci],
                "best_zero_shot": best,
                "models": estimates,
            }
        block["headroom"] = {
            name.removeprefix("delta|"): both(name)
            for name in sorted(point)
            if name.startswith("delta|")
        }
        pools[pool] = block

    # 3. Chart-ready arrays.
    scope_names = list(SCOPES)
    heat_models = [mdl for mdl in MODELS if mdl in accuracy]
    hm = [mdl for mdl in HEATMAP_MODELS if mdl in accuracy]

    def cells(field: str) -> list[list[Any]]:
        return [[(accuracy[mdl].get(s) or {}).get(field) for s in scope_names] for mdl in hm]

    chart = {
        "heatmap": {
            "metric": "model-alone PDPL accuracy",
            "models": hm,
            "labels": [MODELS[mdl].label for mdl in hm],
            "scopes": scope_names,
            "accuracy": cells("accuracy"),
            "ci_tables": cells("ci_tables"),
            "measured": [[s in accuracy[mdl] for s in scope_names] for mdl in hm],
            "not_measured_note": "null = not measured: the ALLaM-7B models and Qwen3-8B were "
            "never run on public_real_test, so they have no pooled 849 either",
        },
        "scatter": [
            {
                "model": mdl,
                "label": MODELS[mdl].label,
                "family": MODELS[mdl].family,
                "access": MODELS[mdl].access,
                "fine_tuned": MODELS[mdl].fine_tuned,
                "total_b": MODELS[mdl].total_b,
                "active_b": MODELS[mdl].active_b,
                **{f"{pool}": (accuracy[mdl].get(pool) or {}).get("accuracy") for pool in POOLS},
                **{
                    f"{pool}_ci": (accuracy[mdl].get(pool) or {}).get("ci_tables") for pool in POOLS
                },
                "memory_gb_4bit": memory_gb(MODELS[mdl].total_b) if MODELS[mdl].total_b else None,
            }
            for mdl in heat_models
        ],
        "references": [
            {
                "model": mdl,
                "label": MODELS[mdl].label,
                **{pool: (accuracy[mdl].get(pool) or {}).get("accuracy") for pool in POOLS},
            }
            for mdl in heat_models
            if MODELS[mdl].access == "closed"
        ],
        "curves": {
            pool: block["fits"]["main"].get("curve")
            for pool, block in pools.items()
            if block["fits"]["main"]["status"] == "fitted"
        },
        "tiers": [{"name": n, "gb": gb, "max_total_b": max_params_b(gb)} for n, gb in TIERS],
        "transfer": {
            pool: [
                {"model": mdl, "label": MODELS[mdl].label, **est}
                for mdl, est in block["transfer_estimate"]["models"].items()
            ]
            for pool, block in pools.items()
            if "transfer_estimate" in block
        },
    }
    memory_table = [
        {
            "total_b": n,
            "gb_4bit": memory_gb(n),
            "fits_on": smallest_tier(n),
            "fits_8gb": memory_gb(n) <= TIERS[0][1],
        }
        for n in MEMORY_SIZES
    ]

    sources = {shown(meas.path): sha256(meas.path) for meas in measured.values()}
    return {
        "meta": {
            "question": "what a fine-tuned large model would reach on Discovery's column "
            "classification (model alone), estimated from what was measured",
            "generated_at": now(),
            "code": "ml/eval/scaling_study.py",
            "seed": SEED,
            "resamples": RESAMPLES,
            "protocol": "model alone (diagnostics.model_alone): every scored column, prompt "
            "discovery.classify_column/v1, batches of at most 10 columns of one table, no rules; "
            "a missing or malformed answer counts as wrong",
            "ci_tables": "95% percentile bootstrap resampling whole tables within each test set "
            "(memorization_audit.cluster_bootstrap), joint across models; seed above",
            "ci_columns": "the harness's column bootstrap (metrics.resamples, seed 20261124), as "
            "in docs/evaluation.md and docs/evaluation-frontier.md",
            "method": "error-reduction transfer estimate: fine-tuning removed a share "
            "r = 1 - err_ft / err_base of the untrained model's errors (Qwen3-4B, ALLaM-7B, each "
            "against its own untrained control); a model with zero-shot error e, fine-tuned the "
            "same way, is estimated at 1 - e * (1 - r). Range from the lower to the higher "
            "measured r, central value at their mean, band_from_r_ci from the ends of the r "
            "intervals, joint_95 from the table bootstrap of e and r together. ASSUMPTION: the "
            "share transfers to a stronger model; gains often shrink as the base improves, so "
            "the estimate may be optimistic. It is not a measurement",
            "size_curve": "err(N) = E_inf + B * N^-alpha, kept for a later cloud run; not fitted "
            "here (the open models measured span 4-8.2B; the cloud models were not run)",
            "memory": f"GB = {GB_PER_B} x total parameters (billions) + {OVERHEAD_GB} "
            "(4-bit weights plus context cache and runtime buffers)",
            "parameters_fetched": PARAMS_FETCHED,
            "sources": dict(sorted(sources.items())),
        },
        "models": {
            mdl: {
                **asdict(MODELS[mdl]),
                "file": shown(measured[mdl].path),
                "sets": list(measured[mdl].rows),
                "memory_gb_4bit": memory_gb(MODELS[mdl].total_b) if MODELS[mdl].total_b else None,
                "smallest_tier": smallest_tier(MODELS[mdl].total_b),
            }
            for mdl in heat_models
        },
        "not_measured": {
            mdl: CLOUD_SKIPPED if mdl in CLOUD_MODELS else "no model-alone answers"
            for mdl in MODELS
            if mdl not in measured
        },
        "cloud_models_not_run": {mdl: asdict(MODELS[mdl]) for mdl in CLOUD_MODELS},
        "accuracy": accuracy,
        "pools": pools,
        "compute": {
            "formula": f"GB = {GB_PER_B} x N_total(B) + {OVERHEAD_GB}",
            "tiers": chart["tiers"],
            "table": memory_table,
            "note": "the 8 GB card also drives the Windows desktop (about 2 GB in use, "
            "docs/finetuning.md), so about 6 GB is free for a model",
        },
        "chart": chart,
    }


def cmd_fit(args: argparse.Namespace) -> int:
    data = study()
    out = Path(args.out)
    write_json(out, data)
    print(f"wrote {out}")
    keys = ("zero_shot", "low_r", "high_r", "central", "band_from_r_ci", "joint_95")
    for pool, block in data["pools"].items():
        ratio = {k: (v["value"], v["ci"]) for k, v in block["fine_tuning_ratio"].items()}
        print(pool, "r", ratio, "| size curve:", block["fits"]["main"]["status"])
        for mdl, est in (block.get("transfer_estimate") or {}).get("models", {}).items():
            print("  ", mdl, {k: est[k] for k in keys})
        print("  headroom", {k: (v["value"], v["ci"]) for k, v in block["headroom"].items()})
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="scaling_study", description=__doc__)
    parser.add_argument("--ollama", default="http://localhost:11434")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("cloud", help="ask Ollama cloud models (model alone), cache, score")
    c.add_argument("--model", action="append", help="default: every cloud model of the study")
    c.add_argument("--set", action="append", choices=SETS)
    c.add_argument("--timeout", type=float, default=300.0, help="seconds per request")
    c.add_argument("--pause", type=float, default=1.0, help="seconds after each new request")
    c.add_argument(
        "--waits",
        type=float,
        nargs="*",
        default=[15, 30, 60, 120, 300, 600],
        help="pauses before asking again after a rate limit or server error",
    )
    c.add_argument("--no-score", action="store_true")
    s = sub.add_parser("score", help="model alone from the cache only")
    s.add_argument("--model", action="append", required=True)
    s.add_argument(
        "--accept-missing",
        action="store_true",
        help="score although requests are unanswered (they count as wrong)",
    )
    sh = sub.add_parser("show", help="record what the server reports about the cloud models")
    sh.add_argument("--model", action="append")
    sub.add_parser("restore", help="rebuild the cloud models' caches from ml/eval/scaling_answers")
    f = sub.add_parser("fit", help="the study (committed model-alone files only)")
    f.add_argument("--out", default=str(STUDY_OUT))
    args = parser.parse_args()
    if args.command == "cloud":
        args.model = args.model or list(CLOUD_MODELS)
        args.set = args.set or list(SETS)
        return cmd_cloud(args)
    if args.command == "score":
        return cmd_score(args)
    if args.command == "restore":
        return cmd_restore(args)
    if args.command == "show":
        return cmd_show(args)
    return cmd_fit(args)


if __name__ == "__main__":
    raise SystemExit(main())
