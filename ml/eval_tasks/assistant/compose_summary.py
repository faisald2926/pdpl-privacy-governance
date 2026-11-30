"""Write `eval_results/assistant.json` (the summary the module's API serves) from round 4's runs.

    uv run python ../ml/eval_tasks/assistant/compose_summary.py \
        assistant_round4_new_qwen3_partial.json assistant_round4_new_fallback_partial.json

Round 4 ran each engine once as its own run (the AI engines with `--engine ai`, the fallback
with `--engine fallback`): this merges the chosen AI run and the fallback run into the usual
shape (`engines.ai`, `engines.fallback`), keeping each run's settings.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[3] / "backend/app/modules/assistant/eval_results"


def main() -> None:
    ai_name, fallback_name = sys.argv[1], sys.argv[2]
    ai = json.loads((RESULTS / ai_name).read_text("utf-8"))
    fallback = json.loads((RESULTS / fallback_name).read_text("utf-8"))
    if ai["questions_sha256"] != fallback["questions_sha256"]:
        raise SystemExit("the two runs are not on the same questions")
    summary = {
        **ai,
        "runs": {"ai": ai_name, "fallback": fallback_name},
        "engines": {"ai": ai["engines"]["ai"], "fallback": fallback["engines"]["fallback"]},
    }
    # Further AI models measured on the same questions (options in the AI settings).
    options = [a for a in sys.argv[3:] if not a.startswith("--")]
    for name in options:
        other = json.loads((RESULTS / name).read_text("utf-8"))
        if other["questions_sha256"] != ai["questions_sha256"]:
            raise SystemExit(f"{name} is not on the same questions")
        summary.setdefault("options", {})[other["model"]] = {
            "run": name,
            **other["engines"]["ai"],
        }
    text = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    if "--dry-run" in sys.argv:
        print("dry run: would write assistant.json,", len(text), "characters:", ai_name, "+",
              fallback_name)
        return
    (RESULTS / "assistant.json").write_text(text, "utf-8")
    print("assistant.json:", ai_name, "+", fallback_name)


if __name__ == "__main__":
    main()
