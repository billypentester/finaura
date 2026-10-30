#!/usr/bin/env bash
# Run every quality gate: formatting, lint, types, tests, and API type drift.
#
# Integration tests need FINURA_TEST_DATABASE_URL (see .env.example). If a root
# .env exists it is loaded. Set FINURA_REQUIRE_INTEGRATION=1 to fail instead of
# skipping integration tests when the database URL is missing.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
api="$root/services/api"

if [[ -f "$root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$root/.env"
  set +a
fi

step() { printf '\n==> %s\n' "$*"; }

step "backend: ruff format"
(cd "$api" && uv run ruff format --check src tests migrations)
step "backend: ruff lint"
(cd "$api" && uv run ruff check src tests migrations)
step "backend: mypy (strict)"
(cd "$api" && uv run mypy)
step "backend: alembic migrations match models"
if [[ -n "${FINURA_DATABASE_URL:-}" ]]; then
  (cd "$api" && uv run alembic check)
else
  echo "skipped: FINURA_DATABASE_URL not set"
fi
step "backend: pytest"
(cd "$api" && uv run pytest)

step "shared types: generated file is up to date"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
(cd "$api" && env -u FINURA_DATABASE_URL uv run --quiet python -m finura.cli openapi) > "$tmp/openapi.json"
if ! diff -q "$tmp/openapi.json" "$root/packages/shared-types/openapi.json" >/dev/null; then
  echo "packages/shared-types is stale: run scripts/generate-api-types.sh" >&2
  exit 1
fi
echo "up to date"

step "frontend: typecheck, lint, unit tests"
(cd "$root" && pnpm --filter @finura/web typecheck && pnpm --filter @finura/web lint && pnpm --filter @finura/web test)

step "all checks passed"
