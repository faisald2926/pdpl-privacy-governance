"""Frontier reference for `risk.extract_facts`: export, import and offline scoring.

Same method as Discovery's (`ml/eval/discovery_eval/frontier.py`): the product's own messages
(`prompts/extract_facts.build_messages`, masked description) and the task's JSON schema are
exported without the expected facts; answerer agents write one JSON object per request; the
answers go into this harness's cache (`cache/risk.extract_facts/`, key = sha256 of model + system
+ prompt + schema, model `frontier-reference`) and are scored by `risk_extract_facts.Block`, the
unchanged scorer, offline. An answer that is not a JSON object is cached as invalid; one that
fails the task's schema raises in `AiService.run` like a local model's: both fall back to the
heuristic, exactly as the shipped path does.

Scenarios: `data/scenarios/<folder>` (default `risk`, the 30 scenarios; a later held-out folder
such as `real_descriptions_test` is `--folder <name>`).
"""

from __future__ import annotations

import json
import random
import time
from collections import Counter
from collections.abc import Sequence
from typing import Any

from common import CACHE_DIR, CachingProvider, load_scenarios
from discovery_eval.frontier import (
    FRONTIER_LABEL,
    FRONTIER_MODEL,
    Request,
    load_manifest,
    read_answer,
    write_json,
    write_pack,
)
from risk_extract_facts import (
    OUT as LOCAL_RESULTS,
)
from risk_extract_facts import (
    POLICIES,
    SHIPPED,
    Block,
    expected_types,
    predicted,
    text_of,
    units,
)

from app.core.ai.providers import AiError
from app.core.ai.service import AiService
from app.modules.risk.ai import EXTRACT_FACTS, HeuristicFactExtractor
from app.modules.risk.llm import run_messages, split_messages
from app.modules.risk.prompts import extract_facts as prompt
from app.modules.risk.rules import active_rules
from app.modules.risk.taxonomy import taxonomy

RESULTS = LOCAL_RESULTS.parent / "frontier"
LOCAL = ("iKhalid/ALLaM:7b", "qwen3:8b")
LANGS = ("en", "ar")
BOOTSTRAP = 2000
SEED = 20261124


def task_name(folder: str) -> str:
    return "risk_extract_facts" if folder == "risk" else f"risk_extract_facts_{folder}"


def _labels() -> dict[str, str]:
    return {k: t.label.en for k, t in taxonomy().types.items()}


def collect(folder: str) -> list[Request]:
    labels = _labels()
    schema = EXTRACT_FACTS.json_schema
    out = []
    for sc in load_scenarios(folder):
        for lang in LANGS:
            text = text_of(sc, lang)
            if not text:
                continue
            system, user = split_messages(prompt.build_messages(text, type_labels=labels))
            key = CachingProvider.key(FRONTIER_MODEL, system, user, schema)
            out.append(
                Request(key, system or "", user, schema, {"scenario": sc["id"], "lang": lang})
            )
    return out


def export(folder: str, *, per_file: int) -> dict[str, Any]:
    return write_pack(
        task_name(folder),
        collect(folder),
        per_file=per_file,
        prefix="r",
        extra={"folder": folder, "task_key": EXTRACT_FACTS.key},
    )


def collect_real(set_name: str) -> list[Request]:
    """The v1 (shipped) requests for a Phase-8 set of `risk_p8` (e.g. `real_test`, the frozen
    real descriptions; its loader checks the SHA-256 before anything is read)."""
    from risk_p8 import load_set

    labels = _labels()
    schema = EXTRACT_FACTS.json_schema
    out: dict[str, Request] = {}
    for case in load_set(set_name):
        system, user = split_messages(prompt.build_messages(case.text, type_labels=labels))
        key = CachingProvider.key(FRONTIER_MODEL, system, user, schema)
        meta = {"case": case.id, "lang": case.lang}
        out.setdefault(key, Request(key, system or "", user, schema, meta))
    return list(out.values())


def export_real(set_name: str, *, per_file: int) -> dict[str, Any]:
    return write_pack(
        task_name(set_name),
        collect_real(set_name),
        per_file=per_file,
        prefix=f"{set_name}-",
        extra={"set": set_name, "task_key": EXTRACT_FACTS.key, "prompt": "v1 (shipped)"},
    )


def import_answers(folder: str) -> dict[str, Any]:
    task = task_name(folder)
    manifest = load_manifest(task)
    report: Counter[str] = Counter()
    bad: dict[str, list[str]] = {"missing": [], "not_json_object": [], "schema_invalid": []}
    for rid, info in sorted(manifest["requests"].items()):
        text = read_answer(task, rid)
        entry: dict[str, Any] = {
            "task": EXTRACT_FACTS.key,
            "model": FRONTIER_MODEL,
            "seconds": None,
        }
        raw: Any = None
        if text is not None:
            try:
                raw = json.loads(text)
            except ValueError:
                raw = None
        if text is None:
            bad["missing"].append(rid)
            entry |= {"ok": False, "error": "ai_no_answer", "invalid": True}
        elif not isinstance(raw, dict):
            bad["not_json_object"].append(rid)
            entry |= {"ok": False, "error": "ai_invalid_output", "invalid": True}
        else:
            entry |= {"ok": True, "output": raw}
            try:
                EXTRACT_FACTS.output.model_validate(raw)
            except ValueError:
                bad["schema_invalid"].append(rid)  # falls back at scoring time, like Ollama's
        entry["frontier_request"] = rid
        path = CACHE_DIR / EXTRACT_FACTS.key / f"{info['key']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        text_out = json.dumps(entry, ensure_ascii=False, indent=1) + "\n"
        path.write_text(text_out, encoding="utf-8", newline="\n")
        report["requests"] += 1
    result = {
        "task": task,
        "requests": report["requests"],
        "valid": report["requests"] - sum(len(v) for v in bad.values()),
        **{k: len(v) for k, v in bad.items()},
        "ids": bad,
        "exported_at": manifest["exported_at"],
        "imported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    write_json(RESULTS / f"import_{task}.json", result)
    return result


# ---------------------------------------------------------------------- scoring
def run_blocks(
    model: str, lang: str, scenarios: Sequence[dict[str, Any]], cached: CachingProvider
) -> tuple[dict[str, Block], list[str]]:
    """`risk_extract_facts.run_model`, keeping the Blocks (per-case rows) for intervals."""
    rules, tax = active_rules(), taxonomy()
    required = [f.path for f in rules.required_facts]
    service = AiService(cached, models={EXTRACT_FACTS.key: model}, timeout_s=600)
    blocks = {policy: Block() for policy in POLICIES}
    ids: list[str] = []
    for sc in scenarios:
        text = text_of(sc, lang)
        if not text:
            continue
        ids.append(sc["id"])
        messages = prompt.build_messages(text, type_labels=_labels())
        try:
            raw = run_messages(service, EXTRACT_FACTS, messages)
        except AiError as exc:
            out = HeuristicFactExtractor().extract(text, required=required)
            for block in blocks.values():
                block.fallbacks[exc.code] += 1
                block.add(sc, *predicted(out))
            continue
        for policy, block in blocks.items():
            out = prompt.parse(
                raw, text, required=required, rules=rules, taxonomy=tax, grounding=policy
            )
            block.dropped.update(d.reason for d in out.dropped)
            block.add(sc, *predicted(out))
    return blocks, ids


def case_counts(block: Block, scenarios: Sequence[dict[str, Any]]) -> list[tuple[int, int, int]]:
    """(tp, fp, fn) per case, from the Block's rows and the expected units."""
    by_id = {sc["id"]: sc for sc in scenarios}
    out = []
    for row in block.rows:
        sc = by_id[row["id"]]
        expected = units(dict(sc["facts"].items()), expected_types(sc["facts"]))
        fn = len(row["false_negatives"])
        out.append((len(expected) - fn, len(row["false_positives"]), fn))
    return out


def f1(counts: Sequence[tuple[int, int, int]], idx: Sequence[int] | None = None) -> float:
    picked = [counts[i] for i in idx] if idx is not None else counts
    tp, fp, fn = (sum(c[k] for c in picked) for k in range(3))
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def _resamples(n: int) -> list[list[int]]:
    rng = random.Random(SEED)  # noqa: S311 - reproducible resampling
    return [[rng.randrange(n) for _ in range(n)] for _ in range(BOOTSTRAP)]


def _interval(values: list[float]) -> list[float]:
    ordered = sorted(values)
    lo = ordered[round(0.025 * (len(ordered) - 1))]
    hi = ordered[round(0.975 * (len(ordered) - 1))]
    return [round(lo, 3), round(hi, 3)]


def score(folder: str) -> dict[str, Any]:
    scenarios = load_scenarios(folder)
    cached = CachingProvider(None)  # offline: cache only
    models = [*LOCAL, FRONTIER_MODEL]
    counts: dict[tuple[str, str, str], list[tuple[int, int, int]]] = {}
    results: dict[str, Any] = {}
    for model in models:
        results[model] = {}
        for lang in LANGS:
            blocks, _ = run_blocks(model, lang, scenarios, cached)
            entry: dict[str, Any] = {}
            for policy, block in blocks.items():
                summary = block.as_dict(with_rows=policy == SHIPPED)
                c = case_counts(block, scenarios)
                counts[(model, lang, policy)] = c
                samples = _resamples(len(c))
                summary["fields"]["f1_ci"] = _interval([f1(c, idx) for idx in samples])
                entry[policy] = summary
            results[model][lang] = entry
    paired: dict[str, Any] = {}
    for model in LOCAL:
        for lang in LANGS:
            for policy in POLICIES:
                ours, theirs = counts[(FRONTIER_MODEL, lang, policy)], counts[(model, lang, policy)]
                samples = _resamples(len(ours))
                deltas = [f1(ours, idx) - f1(theirs, idx) for idx in samples]
                ci = _interval(deltas)
                paired[f"{model}|{lang}|{policy}"] = {
                    "delta": round(f1(ours) - f1(theirs), 3),
                    "ci": ci,
                    "significant": ci[0] > 0 or ci[1] < 0,
                }
    committed = json.loads(LOCAL_RESULTS.read_text(encoding="utf-8"))["results"]
    check = {
        f"{model}|{lang}|{policy}": committed[model][lang][policy]["fields"]["f1"]
        == results[model][lang][policy]["fields"]["f1"]
        for model in LOCAL
        for lang in LANGS
        for policy in POLICIES
        if folder == "risk" and model in committed
    }
    out = {
        "task": EXTRACT_FACTS.key,
        "folder": folder,
        "scenarios": len(scenarios),
        "model": FRONTIER_MODEL,
        "label": FRONTIER_LABEL,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "shipped_grounding_policy": SHIPPED,
        "raw_policy": "none",
        "ci": f"95% percentile bootstrap over scenarios ({BOOTSTRAP} resamples, seed {SEED}); "
        "paired deltas use the same resamples",
        "local_reproduced_from_cache": check,
        "cache": {"hits": cached.hits, "misses": cached.misses},
        "results": results,
        "paired_frontier_minus": paired,
    }
    write_json(RESULTS / f"{task_name(folder)}.json", out)
    return out


# ---------------------------------------------------------------------- Phase 8 sets
P8_RESULTS = LOCAL_RESULTS.parent / "phase8"
P8_COMPARE = {
    "real_test": {
        "heuristic": "baseline__real_test__heuristic__qwen3-8b.json",
        "qwen3:8b v1 (shipped prompt)": "baseline__real_test__v1__qwen3-8b.json",
        "qwen3:8b v2": "final__real_test__v2__qwen3-8b.json",
        "qwen3:8b v2 without evidence pass": "final__real_test__v2_noev__qwen3-8b.json",
    },
    "scenarios": {
        "heuristic": "baseline_cached__scenarios__heuristic__qwen3-8b.json",
        "qwen3:8b v1 (Phase 7 cache)": "baseline_cached__scenarios__v1__qwen3-8b.json",
        "qwen3:8b v1 (Phase 8 live rerun)": "baseline_live__scenarios__v1__qwen3-8b.json",
        "qwen3:8b v2": "final__scenarios__v2__qwen3-8b.json",
        "qwen3:8b v2 without evidence pass": "final__scenarios__v2_noev__qwen3-8b.json",
    },
}


def score_real(sets: Sequence[str] = ("real_test", "scenarios")) -> dict[str, Any]:
    """The Phase-8 scorer (`risk_p8.py`, unchanged) on the frontier answers with the v1 (shipped)
    prompt, offline, then paired bootstrap deltas (`risk_compare.paired`) against the Phase-8
    committed qwen3:8b runs on the same cases."""
    import sys

    import risk_p8
    from risk_compare import f1 as micro_f1
    from risk_compare import paired

    out_dir = RESULTS / "phase8"
    risk_p8.OUT = out_dir  # the scorer writes its usual file, beside the other frontier results
    argv = sys.argv
    sys.argv = [
        "risk_p8.py",
        "--sets",
        *sets,
        "--candidates",
        "v1",
        "--models",
        FRONTIER_MODEL,
        "--label",
        "frontier",
        "--offline",
    ]
    try:
        risk_p8.main()
    finally:
        sys.argv = argv
    result: dict[str, Any] = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "sets": {}}
    for set_name in sets:
        ours_doc = json.loads(
            (out_dir / f"frontier__{set_name}__v1__{FRONTIER_MODEL}.json").read_text("utf-8")
        )
        block: dict[str, Any] = {"frontier": ours_doc["results"], "compared": {}}
        for label, file in P8_COMPARE.get(set_name, {}).items():
            doc = json.loads((P8_RESULTS / file).read_text("utf-8"))
            entry: dict[str, Any] = {"file": file, "results": doc["results"], "paired": {}}
            for lang in (None, "en", "ar"):
                a_rows = [r for r in doc["cases"] if lang is None or r["lang"] == lang]
                keyed = {(r["id"], r["lang"]): r for r in ours_doc["cases"]}
                a_rows = [r for r in a_rows if (r["id"], r["lang"]) in keyed]
                b_rows = [keyed[(r["id"], r["lang"])] for r in a_rows]
                if not a_rows:
                    continue
                for key in ("shipped", "raw"):
                    entry["paired"][f"{lang or 'all'}|{key}"] = paired(
                        a_rows, b_rows, micro_f1, key
                    )
            block["compared"][label] = entry
        result["sets"][set_name] = block
    write_json(out_dir / "comparison.json", result)
    return result
