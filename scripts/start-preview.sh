#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
preview_root="$PWD"
preview_dist="${PREVIEW_DIST:-$preview_root/data/preview-ui/current}"
if [[ "$preview_dist" != /* ]]; then preview_dist="$preview_root/$preview_dist"; fi
if [[ -f "$preview_dist/backend-image.txt" ]]; then
  expected_backend="$(cat "$preview_dist/backend-image.txt")"
  available_backend="$(docker image inspect fundthesia-backend:ui-preview --format '{{.Id}}')"
  if [[ "$expected_backend" != "$available_backend" ]]; then
    printf 'The selected backend image does not match the pinned preview assets. Publish a matched release first.\n' >&2
    exit 1
  fi
fi
source scripts/local-postgres.sh
ensure_local_postgres >/dev/null
docker compose -f docker-compose.preview.yaml up -d --no-build
cd ui
# A source build must not silently replace a running release. Deployments
# publish their tested assets here; a fresh install builds them once.
if [[ ! -f "$preview_dist/index.html" ]]; then
  npm run build -- --outDir "$preview_dist"
fi
if [[ ! -f "$preview_dist/backend-image.txt" ]]; then
  docker image inspect fundthesia-backend:ui-preview --format '{{.Id}}' > "$preview_dist/backend-image.txt"
fi
if curl -fsS http://127.0.0.1:4173 2>/dev/null | grep -q '<title>Fundthesia</title>'; then
  if ! curl -fsSI http://127.0.0.1:4173 2>/dev/null | grep -qi 'X-Fundthesia-Preview: pinned-assets'; then
    printf 'Port 4173 is serving an older preview runner. Stop it before starting the pinned preview.\n' >&2
    exit 1
  fi
  if ! cmp -s "$preview_dist/index.html" <(curl -fsS http://127.0.0.1:4173); then
    printf 'Port 4173 is serving different preview assets. Stop it before selecting another release.\n' >&2
    exit 1
  fi
  printf 'Reusing the pinned preview at http://localhost:4173\n'
  exit 0
fi
API_URL=http://127.0.0.1:8001 PREVIEW_DIST="$preview_dist" exec npm run preview -- --host 127.0.0.1 --port 4173 --strictPort
