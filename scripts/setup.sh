#!/usr/bin/env sh
# First-run setup for Linux/macOS/Git Bash.
# 1. Creates .env from .env.example with random secrets (an existing .env is never overwritten).
# 2. Prints the admin and demo credentials once.
# 3. Builds and starts the stack (skip with --no-start).
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.env"
EXAMPLE="$ROOT/.env.example"
START=1

for arg in "$@"; do
  case "$arg" in
    --no-start) START=0 ;;
    -h|--help)
      echo "usage: scripts/setup.sh [--no-start]"
      exit 0
      ;;
    *)
      echo "unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

rand_alnum() {
  # $1 = length; letters and digits only, safe inside URLs and sed replacements.
  LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "$1"
}

fernet_key() {
  # Fernet keys are urlsafe base64 of 32 random bytes.
  head -c 32 /dev/urandom | base64 | tr -d '\n' | tr '+/' '-_'
}

if [ -f "$ENV_FILE" ]; then
  echo ".env already exists; keeping it (delete it to regenerate secrets)."
  echo "Your sign-in passwords are in .env. To show them:"
  echo "  grep -E '^(ADMIN_USERNAME|ADMIN_PASSWORD|DEMO_PASSWORD)=' .env"
else
  [ -f "$EXAMPLE" ] || { echo "missing $EXAMPLE" >&2; exit 1; }
  POSTGRES_PASSWORD="$(rand_alnum 32)"
  APP_DB_PASSWORD="$(rand_alnum 32)"
  SECRET_KEY="$(rand_alnum 64)"
  ENCRYPTION_KEY="$(fernet_key)"
  ADMIN_PASSWORD="$(rand_alnum 20)"
  DEMO_PASSWORD="$(rand_alnum 16)"
  TARGET_DB_PASSWORD="$(rand_alnum 32)"
  TARGET_DB_READER_PASSWORD="$(rand_alnum 32)"

  umask 077
  sed \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$POSTGRES_PASSWORD|" \
    -e "s|^APP_DB_PASSWORD=.*|APP_DB_PASSWORD=$APP_DB_PASSWORD|" \
    -e "/^DATABASE_URL=/s|__generated__|$APP_DB_PASSWORD|" \
    -e "s|^SECRET_KEY=.*|SECRET_KEY=$SECRET_KEY|" \
    -e "s|^ENCRYPTION_KEY=.*|ENCRYPTION_KEY=$ENCRYPTION_KEY|" \
    -e "s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=$ADMIN_PASSWORD|" \
    -e "s|^DEMO_PASSWORD=.*|DEMO_PASSWORD=$DEMO_PASSWORD|" \
    -e "s|^TARGET_DB_PASSWORD=.*|TARGET_DB_PASSWORD=$TARGET_DB_PASSWORD|" \
    -e "s|^TARGET_DB_READER_PASSWORD=.*|TARGET_DB_READER_PASSWORD=$TARGET_DB_READER_PASSWORD|" \
    "$EXAMPLE" >"$ENV_FILE"
  if grep -v "^#" "$ENV_FILE" | grep -q "__generated__"; then
    echo "setup: a generated value was not written to .env" >&2
    rm -f "$ENV_FILE"
    exit 1
  fi

  ADMIN_USERNAME="$(sed -n 's/^ADMIN_USERNAME=//p' "$ENV_FILE")"
  echo "Created .env with fresh secrets. These credentials are shown only now:"
  echo "  admin:            ${ADMIN_USERNAME:-admin} / $ADMIN_PASSWORD"
  echo "  demo users:       privacy_officer, data_steward, product_manager, auditor / $DEMO_PASSWORD"
  echo "(They are also stored in .env, which is gitignored.)"
fi

if [ "$START" -eq 1 ]; then
  cd "$ROOT"
  docker compose up -d --build
  echo "Athar is starting: http://localhost:8080 (API: http://localhost:8000/api/health)"
  echo ""
  echo "Next:"
  echo "  1. Load the fictional demo company (once the API is healthy, about a minute):"
  echo "       docker compose exec api python -m app.cli seed-demo"
  echo "  2. Open http://localhost:8080 and sign in as privacy_officer (DEMO_PASSWORD) or admin (ADMIN_PASSWORD)."
  echo "  3. Follow TESTING.md: the six test cases and a short tour."
fi
