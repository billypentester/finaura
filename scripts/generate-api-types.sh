#!/usr/bin/env bash
# Regenerate packages/shared-types from the backend's OpenAPI schema.
# The schema is exported without starting the server or touching the database.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="$root/packages/shared-types"

(cd "$root/services/api" && uv run --quiet python -m finura.cli openapi) > "$out/openapi.json"
pnpm --filter @finura/shared-types exec openapi-typescript openapi.json --output src/api.ts
echo "wrote $out/openapi.json and $out/src/api.ts"
