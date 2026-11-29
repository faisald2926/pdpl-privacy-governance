"""Entry point: `cd backend && uv run python ../ml/eval/run_discovery.py <command> ...`."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1] / "backend"

# Results must not depend on the process: one rules producer breaks ties between types found
# inside JSON documents in set order, which follows Python's per-process string hashing. A fixed
# hash seed makes every run of the harness give the same rows (docs/evaluation.md, Phase 5).
if os.environ.get("PYTHONHASHSEED") != "0":
    env = {**os.environ, "PYTHONHASHSEED": "0"}
    raise SystemExit(subprocess.call([sys.executable, *sys.argv], env=env))  # noqa: S603

for path in (str(BACKEND), str(HERE)):
    if path not in sys.path:
        sys.path.insert(0, path)

from discovery_eval.cli import main  # noqa: E402 - needs the paths above

if __name__ == "__main__":
    raise SystemExit(main())
