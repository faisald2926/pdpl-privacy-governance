#!/bin/sh
# Container entry point. `api`: wait for the database, migrate, bootstrap, serve.
# `worker`: wait for the database, run jobs and events. Anything else is executed as given.
set -eu

case "${1:-api}" in
  api)
    python -m app.cli wait-db --timeout 90
    python -m app.cli migrate
    python -m app.cli bootstrap
    exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --no-server-header
    ;;
  worker)
    python -m app.cli wait-db --timeout 90
    exec python -m app.worker
    ;;
  *)
    exec "$@"
    ;;
esac
