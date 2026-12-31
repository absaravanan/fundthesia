#!/usr/bin/env bash
# Reuse the physical database across Compose project renames.
ensure_local_postgres() {
  local pg_volume pg_container attempt
  pg_volume="$(docker compose --profile core config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["volumes"]["pgdata"]["name"])')"
  pg_container="$(docker ps -a --filter "volume=$pg_volume" --filter label=com.docker.compose.service=postgres --format '{{.ID}}')"
  if [[ "$pg_container" == *$'\n'* ]]; then
    printf 'More than one Postgres container uses %s; refusing to start another database.\n' "$pg_volume" >&2
    return 1
  fi
  if [[ -z "$pg_container" ]]; then
    docker compose --profile core up -d postgres >&2
    pg_container="$(docker compose --profile core ps -q postgres)"
  fi
  if [[ -z "$pg_container" ]]; then
    printf 'Could not find the local Postgres container.\n' >&2
    return 1
  fi
  if [[ "$(docker inspect -f '{{.State.Running}}' "$pg_container")" != true ]]; then
    docker start "$pg_container" >&2
  fi
  for attempt in {1..20}; do
    if docker exec "$pg_container" pg_isready -U frontier -d frontier >/dev/null 2>&1; then
      printf '%s\n' "$pg_container"
      return 0
    fi
    sleep 1
  done
  printf 'Local Postgres did not become ready.\n' >&2
  return 1
}
