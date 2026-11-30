"""Frontier reference (docs/evaluation-frontier.md): `cd backend && uv run python
../ml/eval/run_frontier.py <command>`.

    export   --task discovery [--set gold_test ...] | --task risk [--folder risk]
             (another reference model: --name <pack> --model-name <cache name> --alone-only)
    import   --task discovery [--name <pack> --model-name <cache name>] | --task risk
    restore                    # Discovery cache from the committed ml/eval/frontier_answers/
    score    --task discovery [--test ...] [--dev ...] | --task risk [--folder risk]
    report                     # markdown tables from the committed comparison
    charts                     # SVGs under docs/images/

Prompts and answers live outside the repository (`MIZAN_FRONTIER_DIR`, default
S:\\mizan-ft-cache\\frontier). No command calls a model: answers come from answerer agents.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1] / "backend"
TASKS = HERE.parent / "eval_tasks"

# Same pinned hash seed as run_discovery.py: the rules' tie-breaks must give the same rows.
if os.environ.get("PYTHONHASHSEED") != "0":
    env = {**os.environ, "PYTHONHASHSEED": "0"}
    raise SystemExit(subprocess.call([sys.executable, *sys.argv], env=env))  # noqa: S603

for path in (str(BACKEND), str(HERE), str(TASKS)):
    if path not in sys.path:
        sys.path.insert(0, path)

from discovery_eval import frontier as fr  # noqa: E402 - needs the paths above
from discovery_eval.datasets import ALL_SETS  # noqa: E402


def main() -> int:  # noqa: PLR0911, PLR0912, PLR0915 - one flat dispatcher, one branch per command
    parser = argparse.ArgumentParser(prog="run_frontier", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--task", choices=["discovery", "risk"], required=True)
    ex.add_argument("--set", action="append", choices=sorted(ALL_SETS), help="test: both modes")
    ex.add_argument("--dev-set", action="append", choices=sorted(ALL_SETS), help="fit only")
    ex.add_argument("--name", default=fr.TASK, help="pack name of a later Discovery round")
    ex.add_argument("--folder", default="risk")
    ex.add_argument("--real", help="a Phase-8 risk set of risk_p8.py, e.g. real_test")
    ex.add_argument("--per-file", type=int, default=10)
    ex.add_argument(
        "--model-name",
        default=fr.FRONTIER_MODEL,
        help="Discovery: cache name the answers will be imported under (skip what it has)",
    )
    ex.add_argument("--alone-only", action="store_true", help="Discovery: `diagnose` requests")
    im = sub.add_parser("import")
    im.add_argument("--task", choices=["discovery", "risk"], required=True)
    im.add_argument("--name", default=fr.TASK)
    im.add_argument(
        "--model-name",
        default=fr.FRONTIER_MODEL,
        help="Discovery: store the answers under this model name, e.g. claude-fable-reference",
    )
    im.add_argument("--folder", default="risk")
    sub.add_parser("restore")
    sc = sub.add_parser("score")
    sc.add_argument("--task", choices=["discovery", "risk"], required=True)
    sc.add_argument("--test", action="append", choices=sorted(ALL_SETS))
    sc.add_argument("--dev", action="append", choices=sorted(ALL_SETS))
    sc.add_argument("--folder", default="risk")
    sc.add_argument("--phase8", action="store_true", help="Discovery: the Phase-8 referee")
    sc.add_argument(
        "--second-online",
        action="store_true",
        help="Phase 8: ask the lowering rule's second model on Ollama for missing answers "
        "(GPU: take the shared lock first)",
    )
    sc.add_argument("--real", help="risk: a Phase-8 set of risk_p8.py, e.g. real_test")
    sub.add_parser("report")
    sub.add_parser("charts")
    args = parser.parse_args()

    if args.command == "export" and args.task == "discovery":
        sets = args.set or list(fr.DEFAULT_TEST)
        dev = args.dev_set if args.dev_set is not None or args.set else list(fr.DEFAULT_DEV)
        manifest = fr.export_discovery(
            sets,
            dev or [],
            per_file=args.per_file,
            task=args.name,
            model=args.model_name,
            alone_only=args.alone_only,
        )
        print(f"{manifest['requests_total']} requests in {len(manifest['files'])} files")
        return 0
    if args.command == "export":
        import frontier_extract_facts as fx

        manifest = (
            fx.export_real(args.real, per_file=args.per_file)
            if args.real
            else fx.export(args.folder, per_file=args.per_file)
        )
        print(f"{manifest['requests_total']} requests in {len(manifest['files'])} files")
        return 0
    if args.command == "import" and args.task == "discovery":
        print(json.dumps(fr.import_discovery(args.name, args.model_name), indent=1))
        return 0
    if args.command == "import":
        import frontier_extract_facts as fx

        print(json.dumps(fx.import_answers(args.folder), indent=1))
        return 0
    if args.command == "restore":
        from discovery_eval.frontier_p8 import restore_second_opinions

        print(f"{fr.restore_discovery()} cache entries restored")
        print(f"{restore_second_opinions()} second-opinion entries restored (missing ones only)")
        return 0
    if args.command == "score" and args.task == "discovery" and args.phase8:
        from discovery_eval.frontier_p8 import score_phase8

        result = score_phase8(second_online=args.second_online)
        print(json.dumps(result["lowering_coverage"], indent=1))
        return 0
    if args.command == "score" and args.task == "discovery":
        fr.score_discovery(args.test or list(fr.DEFAULT_TEST), args.dev or list(fr.DEFAULT_DEV))
        return 0
    if args.command == "score":
        import frontier_extract_facts as fx

        if args.real:
            res = fx.score_real([args.real, "scenarios"])
            for set_name, block in res["sets"].items():
                for label, entry in block["compared"].items():
                    print(set_name, label, json.dumps(entry["paired"].get("all|shipped")))
            return 0
        out = fx.score(args.folder)
        print(json.dumps(out["local_reproduced_from_cache"], indent=1))
        return 0
    if args.command == "report":
        data = json.loads((fr.RESULTS_DIR / "comparison.json").read_text(encoding="utf-8"))
        print(fr.markdown(data))
        return 0
    from discovery_eval import frontier_charts

    for path in frontier_charts.render_all():
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
