"""Command line of the Discovery evaluation harness.

    cd backend
    uv run python ../ml/eval/run_discovery.py profiles --db shifa_clinic --db masar_fintech
    uv run python ../ml/eval/run_discovery.py fit --model qwen3:8b            # train/dev only
    uv run python ../ml/eval/run_discovery.py run --approach rules --approach rules+llm:qwen3:8b
    uv run python ../ml/eval/run_discovery.py report                          # markdown table
    # Phase 5 (fine-tuned model): calibrate on dev only, then diagnostics
    uv run python ../ml/eval/run_discovery.py fit --model mizan-allam-ft:7b-q4km \
        --set gold_dev --set qafila_logistics --band
    uv run python ../ml/eval/run_discovery.py diagnose --model iKhalid/ALLaM:7b --model <ft>
    uv run python ../ml/eval/run_discovery.py latency --model <name> --dataset masar_fintech
    uv run python ../ml/eval/run_discovery.py scan-time --model <name> --dataset rawabi_retail

`run` writes one JSON per approach to backend/app/modules/discovery/eval_results/ (served by
the "Model evaluation" page) and adds paired differences against the rules baseline.
Diagnostics go to eval_results/diagnostics/ (not shown as approaches on the page).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx

from app.modules.discovery.ai.prompt import PROMPT_VERSION
from discovery_eval import diagnostics as diag
from discovery_eval import metrics as m
from discovery_eval.datasets import (
    ALL_SETS,
    FIT_SETS,
    SYNTHETIC_SETS,
    TEST_SETS,
    cached_profiles,
    load,
    trained_on,
    verify_gold_checksums,
)
from discovery_eval.fit import GRID, fit_model
from discovery_eval.llm import CachingLabeler
from discovery_eval.runner import Approach, score

BACKEND = Path(__file__).resolve().parents[3] / "backend"
RESULTS = BACKEND / "app" / "modules" / "discovery" / "eval_results"
HEADLINE = (
    "pdpl_accuracy",
    "sensitive_recall",
    "personal_or_sensitive_recall",
    "over_flag_rate",
    "type_accuracy",
    "ndmo_accuracy",
    "review_share",
)

PROTOCOL = {
    "held_out_by": "database (no database appears in two splits)",
    "test_sets": list(TEST_SETS),
    "fit_sets": list(FIT_SETS),
    "gold_test_frozen": (
        "data/gold/public_gold_v1_test.jsonl, sha256 checked against data/gold/CHECKSUMS"
    ),
    "tuning": (
        "prompt, rules, AI strength and calibration were chosen on train/dev only; "
        "test sets are only scored"
    ),
    "ci": (
        f"95% percentile bootstrap over columns ({m.BOOTSTRAP} resamples, seed {m.SEED}); "
        "deltas are paired"
    ),
    "invocation": (
        "selective: the model sees only columns the rules did not place in the high band; "
        "at most 10 columns of one table per request; temperature 0; JSON schema enforced"
    ),
    "masking": (
        "the model sees names, types, comments, statistics, value shapes and masked samples; "
        "free text only as short excerpts with identifiers replaced by tags"
    ),
}


def _unload(model: str, base_url: str) -> None:
    """Free the GPU after a model's run (keep_alive 0, no generation)."""
    with contextlib.suppress(httpx.HTTPError):
        httpx.post(f"{base_url}/api/generate", json={"model": model, "keep_alive": 0}, timeout=30)


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    path.write_bytes(text.encode("utf-8"))  # LF on every platform


def _add_deltas(results_dir: Path) -> None:
    """Paired differences of every model approach against the rules baseline, per dataset."""
    rules_path = results_dir / "rules.json"
    if not rules_path.is_file():
        return
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    for path in sorted(results_dir.glob("rules_llm_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for name, block in data["datasets"].items():
            base = rules["datasets"].get(name)
            if base is None:
                continue
            ours = [m.Row.from_dict(r) for r in block["rows"]]
            theirs = [m.Row.from_dict(r) for r in base["rows"]]
            block["delta_vs_rules"] = m.paired_delta(ours, theirs, m.resamples(len(ours)))
        _write(path, data)


def cmd_profiles(args: argparse.Namespace) -> int:
    for db in args.db:
        started = time.monotonic()
        profiles = cached_profiles(db, host=args.host, port=args.port, refresh=args.refresh)
        print(f"{db}: {len(profiles)} columns cached ({time.monotonic() - started:.1f}s)")
    return 0


def cmd_fit(args: argparse.Namespace) -> int:
    names = args.set or list(FIT_SETS)
    bad = [n for n in names if n in TEST_SETS]
    if bad:
        print(f"refusing to fit on test sets: {bad}", file=sys.stderr)
        return 2
    seen = sorted(set(names) & trained_on(args.model))
    if seen:
        print(f"refusing to fit {args.model} on sets it was trained on: {seen}", file=sys.stderr)
        return 2
    sets = [load(n, host=args.host, port=args.port) for n in names]
    labeler = CachingLabeler(
        args.model, base_url=args.ollama, timeout_s=args.timeout, offline=args.offline
    )
    print(f"fitting {args.model} on {names} ({sum(len(s.scored_keys) for s in sets)} columns)")
    artifact = fit_model(args.model, sets, labeler, grid=args.grid or GRID)
    print(
        f"saved: policy {artifact.category_policy}, strength {artifact.ai_strength}, "
        f"{artifact.n_samples} samples"
    )
    if args.band:
        _fit_band(args, names, sets, labeler, artifact)
    if not args.offline:
        _unload(args.model, args.ollama)
    return 0


def _fit_band(
    args: argparse.Namespace,
    names: list[str],
    sets: list[Any],
    labeler: CachingLabeler,
    artifact: Any,
) -> None:
    """Choose the agreement band on the fitting sets and store it in the model's artifact."""
    from app.modules.discovery.ai.calibration import AgreementBandSpec, save_artifact

    selection = diag.band_candidates(args.model, sets, labeler)
    chosen = diag.choose_band(selection)
    for c in selection["candidates"]:
        print(f"  band {c}")
    print(f"  rules high band on these sets: {selection['rules']}; chosen: {chosen}")
    record = {
        "criterion": "largest high band whose precision is at least the rules-only high "
        "band's on the same (dev) sets; ties to the stricter candidate",
        "sets": names,
        **selection,
    }
    if chosen is None:
        artifact.agreement_band = None
        artifact.selection["agreement_band"] = {"chosen": None, **record}
    else:
        artifact.agreement_band = AgreementBandSpec(
            min_certainty=chosen["min_certainty"], match=chosen["match"], selection=record
        )
    save_artifact(artifact)


def cmd_fit_lowering(args: argparse.Namespace) -> int:
    """Phase 8: choose the model's safe-lowering rule on dev sets only (after `fit`)."""
    from discovery_eval.lowering import fit_lowering

    names = args.set or []
    bad = [n for n in names if n in TEST_SETS]
    seen = sorted(set(names) & trained_on(args.model))
    if not names or bad or seen:
        print(f"need dev sets; refusing test {bad} / trained-on {seen}", file=sys.stderr)
        return 2
    sets = [load(n, host=args.host, port=args.port) for n in names]
    labeler = CachingLabeler(
        args.model, base_url=args.ollama, timeout_s=args.timeout, offline=args.offline
    )
    selection = fit_lowering(
        args.model,
        sets,
        labeler,
        args.second or [],
        second_only=args.second_only,
        save=not args.report,
    )
    if args.report:  # Phase 8 candidate D: the shipped calibrator is left untouched
        _write(
            Path(args.report), {"model": args.model, "second_only": args.second_only, **selection}
        )
    print(f"chosen: {selection['chosen']}")
    if not args.offline:
        _unload(args.model, args.ollama)
        for second in args.second or []:
            _unload(second, args.ollama)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    approaches = [Approach.parse(a) for a in args.approach]
    names = args.dataset or list(TEST_SETS)
    verify_gold_checksums()
    sets = [load(n, host=args.host, port=args.port) for n in names]
    results_dir = Path(args.out)
    for approach in approaches:
        labeler = (
            CachingLabeler(
                approach.model, base_url=args.ollama, timeout_s=args.timeout, offline=args.offline
            )
            if approach.model
            else None
        )
        path = results_dir / approach.file_name
        existing = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        datasets: dict[str, Any] = dict(existing.get("datasets") or {})
        for ds in sets:
            print(
                f"{approach.name} on {ds.name} ({len(ds.scored_keys)} scored columns) ...",
                flush=True,
            )
            block = score(approach, ds, labeler, mode=args.mode)
            datasets[ds.name] = block
            line = ", ".join(
                f"{k}={block['metrics'][k]:.3f}"
                for k in HEADLINE
                if block["metrics"][k] is not None
            )
            keys = ("calls", "from_cache", "generated", "latency_mean_s")
            print(f"  {line}; ai={ {k: block['ai'].get(k) for k in keys} }")
        _write(
            path,
            {
                "approach": approach.name,
                "model": approach.model,
                "prompt_version": PROMPT_VERSION if approach.model else None,
                "mode": args.mode if approach.model else None,
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "protocol": PROTOCOL,
                "datasets": datasets,
            },
        )
        if labeler is not None:
            labeler.transport.shutdown()
            if not args.offline:
                _unload(labeler.model, args.ollama)
    _add_deltas(results_dir)
    return 0


def _diag_path(results_dir: Path, name: str) -> Path:
    return results_dir / "diagnostics" / name


def _headline(metrics: dict[str, Any]) -> str:
    keys = ("pdpl_accuracy", "sensitive_recall", "over_flag_rate", "type_accuracy", "ndmo_accuracy")
    return ", ".join(f"{k}={metrics[k]:.3f}" for k in keys if metrics.get(k) is not None)


def cmd_diagnose(args: argparse.Namespace) -> int:
    """Each model alone (no rules) on every scored column, plus paired changes between models."""
    names = args.dataset or list(TEST_SETS)
    verify_gold_checksums()
    sets = [load(n, host=args.host, port=args.port) for n in names]
    path = _diag_path(Path(args.out), "model_alone.json")
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    data.setdefault("models", {})
    for model in args.model:
        labeler = CachingLabeler(
            model, base_url=args.ollama, timeout_s=args.timeout, offline=args.offline
        )
        blocks = data["models"].setdefault(model, {})
        for ds in sets:
            print(f"{model} alone on {ds.name} ...", flush=True)
            rows, stats = diag.model_alone(ds, labeler)
            blocks[ds.name] = diag.block(rows, {"ai": stats})
            print(f"  {_headline(blocks[ds.name]['metrics'])}; {stats}", flush=True)
        labeler.transport.shutdown()
        if not args.offline:
            _unload(model, args.ollama)
    models = list(data["models"])
    pairs = {}
    for i, a in enumerate(models):
        for b in models[i + 1 :]:
            for name in names:
                ra, rb = data["models"][a].get(name), data["models"][b].get(name)
                if not ra or not rb:
                    continue
                rows_a = [m.Row.from_dict(r) for r in ra["rows"]]
                rows_b = [m.Row.from_dict(r) for r in rb["rows"]]
                pairs[f"{b} vs {a} on {name}"] = m.paired_delta(
                    rows_b, rows_a, m.resamples(len(rows_b))
                )
    data["paired"] = pairs
    data["protocol"] = (
        "every scored column sent to the model alone (batches of at most 10 columns of one "
        "table, the scan's prompt); the stated category, type and NDMO level are scored; a "
        "column without a valid answer counts as unknown/personal/confidential"
    )
    data["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    _write(path, data)
    return 0


def _merge_runs(path: Path, results: list[dict[str, Any]]) -> None:
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"runs": []}
    keys = {(r["model"], r["dataset"]) for r in results}
    data["runs"] = [r for r in data["runs"] if (r["model"], r["dataset"]) not in keys] + results
    _write(path, data)


def cmd_latency(args: argparse.Namespace) -> int:
    results = []
    for model in args.model:
        for name in args.dataset or ["masar_fintech"]:
            result = diag.latency(
                model, load(name), base_url=args.ollama, n=args.n, timeout_s=args.timeout
            )
            print(result, flush=True)
            results.append(result)
        _unload(model, args.ollama)
    _merge_runs(_diag_path(Path(args.out), "latency.json"), results)
    return 0


def cmd_scan_time(args: argparse.Namespace) -> int:
    results = []
    for model in args.model:
        for name in args.dataset or ["rawabi_retail"]:
            result = diag.scan_time(model, load(name), base_url=args.ollama, timeout_s=args.timeout)
            print(result, flush=True)
            results.append(result)
        _unload(model, args.ollama)
    _merge_runs(_diag_path(Path(args.out), "scan_time.json"), results)
    return 0


def cmd_band_gate(args: argparse.Namespace) -> int:
    from discovery_eval.band_gate import gate

    for model, accepted in gate(Path(args.out), args.model).items():
        print(f"{model}: agreement band {'accepted' if accepted else 'rejected and removed'}")
    return 0


def cmd_phase5_report(args: argparse.Namespace) -> int:
    from discovery_eval.phase5 import report

    print(report(Path(args.out), args.base or ["iKhalid/ALLaM:7b"], args.ft))
    return 0


def cmd_phase8_report(args: argparse.Namespace) -> int:
    from discovery_eval.phase8 import report, write_summary

    results = Path(args.out) / "phase8"
    print(report(results))
    print(f"\nsummary: {write_summary(results)}")
    return 0


def _fmt(value: float | None, ci: Sequence[float] | None) -> str:
    if value is None:
        return "n/a"
    text = f"{100 * value:.1f}%"
    if ci:
        text += f" [{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]"
    return text


def cmd_report(args: argparse.Namespace) -> int:
    results_dir = Path(args.out)
    files = sorted(results_dir.glob("*.json"), key=lambda p: (p.name != "rules.json", p.name))
    data = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    names = [n for n in ALL_SETS if any(n in d["datasets"] for d in data)]
    for name in names:
        print(f"\n**{name}**\n")
        print(
            "| Approach | Columns | "
            + " | ".join(h.replace("_", " ") for h in HEADLINE)
            + " | AI calls | Mean latency |"
        )
        print("|---|---|" + "---|" * len(HEADLINE) + "---|---|")
        for d in data:
            block = d["datasets"].get(name)
            if block is None:
                continue
            cells = [_fmt(block["metrics"][h], block["ci"].get(h)) for h in HEADLINE]
            ai = block.get("ai") or {}
            latency = f"{ai['latency_mean_s']:.1f} s" if ai.get("latency_mean_s") else "-"
            print(
                f"| {d['approach']} | {block['columns']} | "
                + " | ".join(cells)
                + f" | {ai.get('calls', 0)} | {latency} |"
            )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="discovery-eval",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--host", default="localhost", help="target-db host")
    parser.add_argument("--port", type=int, default=5434, help="target-db port")
    parser.add_argument("--ollama", default="http://localhost:11434")
    parser.add_argument("--timeout", type=float, default=180.0, help="seconds per model request")
    parser.add_argument("--out", default=str(RESULTS))
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("profiles", help="read synthetic profiles from target-db into the cache")
    p.add_argument("--db", action="append", default=None)
    p.add_argument("--refresh", action="store_true")
    f = sub.add_parser("fit", help="fit a model's calibration on train/dev only")
    f.add_argument("--model", required=True)
    f.add_argument("--set", action="append", choices=sorted(ALL_SETS))
    f.add_argument("--grid", type=float, action="append")
    f.add_argument("--offline", action="store_true", help="use cached answers only")
    f.add_argument(
        "--band",
        action="store_true",
        help="also choose the agreement band (model agreement may reach the high band) here",
    )
    fl = sub.add_parser("fit-lowering", help="Phase 8: choose the safe-lowering rule on dev")
    fl.add_argument("--model", required=True)
    fl.add_argument("--set", action="append", choices=sorted(ALL_SETS))
    fl.add_argument("--second", action="append", help="candidate second-opinion models")
    fl.add_argument("--offline", action="store_true")
    fl.add_argument(
        "--second-only",
        action="store_true",
        help="only a second model, no self-consistency, sensitive never lowered",
    )
    fl.add_argument("--report", help="write the selection here and leave the calibrator as is")
    d = sub.add_parser("diagnose", help="each model alone (no rules) on the held-out sets")
    d.add_argument("--model", action="append", required=True)
    d.add_argument("--dataset", action="append", choices=sorted(ALL_SETS))
    d.add_argument("--offline", action="store_true")
    lt = sub.add_parser("latency", help="time fresh requests (scratch cache)")
    lt.add_argument("--model", action="append", required=True)
    lt.add_argument("--dataset", action="append", choices=sorted(ALL_SETS))
    lt.add_argument("--n", type=int, default=20)
    st = sub.add_parser("scan-time", help="rules + AI over one database, fresh requests")
    st.add_argument("--model", action="append", required=True)
    st.add_argument("--dataset", action="append", choices=sorted(ALL_SETS))
    r = sub.add_parser("run", help="score approaches on datasets (default: the held-out sets)")
    r.add_argument("--approach", action="append", required=True)
    r.add_argument("--dataset", action="append", choices=sorted(ALL_SETS))
    r.add_argument("--mode", choices=["selective", "all"], default="selective")
    r.add_argument("--offline", action="store_true", help="use cached answers only")
    sub.add_parser("report", help="print the committed results as markdown")
    bg = sub.add_parser("band-gate", help="check a dev-chosen agreement band on test (once)")
    bg.add_argument("--model", action="append", required=True)
    p5 = sub.add_parser("phase5-report", help="Phase-5 tables: rules / base / fine-tuned")
    p5.add_argument("--base", action="append", help="comparison models (repeatable)")
    p5.add_argument("--ft", default="mizan-allam-ft:7b-q4km")
    sub.add_parser("phase8-report", help="Phase-8 tables: baseline (main) vs Phase-8 runs")
    args = parser.parse_args(argv)
    if args.command == "profiles":
        args.db = args.db or list(SYNTHETIC_SETS)
    commands = {
        "profiles": cmd_profiles,
        "fit": cmd_fit,
        "fit-lowering": cmd_fit_lowering,
        "run": cmd_run,
        "diagnose": cmd_diagnose,
        "latency": cmd_latency,
        "scan-time": cmd_scan_time,
        "phase5-report": cmd_phase5_report,
        "phase8-report": cmd_phase8_report,
        "band-gate": cmd_band_gate,
    }
    return commands.get(args.command, cmd_report)(args)
