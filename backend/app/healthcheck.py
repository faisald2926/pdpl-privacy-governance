"""Container healthcheck: `python -m app.healthcheck` (API by default, worker heartbeat with
MIZAN_PROCESS=worker). Exit code 0 = healthy."""

from __future__ import annotations

import os
import sys
import time
import urllib.request

from app.worker import HEARTBEAT_FILE

API_HEALTH_URL = "http://127.0.0.1:8000/api/health"
MAX_HEARTBEAT_AGE_S = 90


def check() -> bool:
    if os.environ.get("MIZAN_PROCESS", "api") == "worker":
        try:
            return time.time() - HEARTBEAT_FILE.stat().st_mtime < MAX_HEARTBEAT_AGE_S
        except OSError:
            return False
    try:
        with urllib.request.urlopen(API_HEALTH_URL, timeout=5) as response:
            return bool(response.status == 200)
    except OSError:
        return False


if __name__ == "__main__":
    sys.exit(0 if check() else 1)
