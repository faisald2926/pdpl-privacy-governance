"""DEV-ONLY: run the API with the dev explore adapter, for local browser checks.

    cd backend
    DATABASE_URL=... uv run python ../ml/eval_tasks/assistant/dev_server.py --port 8113

The product never imports this. It wraps `create_app()` and fixes `catalog.query` and
`risk.query` to the dev adapter (`dev_adapter.py`) until the real explore implementations are
merged; pass `--real` to use whatever the installed modules provide.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
for path in (str(BACKEND), str(HERE)):
    if path not in sys.path:
        sys.path.insert(0, path)

import uvicorn  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.registry import ModuleRegistry  # noqa: E402
from app.main import create_app  # noqa: E402

_KEEP: list[object] = []

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8113)
    parser.add_argument("--real", action="store_true", help="no dev adapter")
    args = parser.parse_args()
    settings = get_settings()
    registry = ModuleRegistry.discover(settings)
    if not args.real:
        from dev_adapter import dev_capabilities

        # Keep a reference: a collected generator context manager would undo the override.
        _KEEP.append(registry.override_capabilities(dev_capabilities()))
        _KEEP[-1].__enter__()
    app = create_app(settings, registry=registry)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
