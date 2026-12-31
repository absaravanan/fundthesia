#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/local-postgres.sh
pg_container="$(ensure_local_postgres)"
umask 077
backup_dir="data/backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup_dir"
docker exec "$pg_container" pg_dump -U frontier -d frontier -Fc --no-owner > "$backup_dir/frontier.dump"
docker exec -i "$pg_container" pg_restore --list < "$backup_dir/frontier.dump" > "$backup_dir/contents.txt"
shasum -a 256 "$backup_dir/frontier.dump" > "$backup_dir/SHA256SUMS"
tar -czf "$backup_dir/files.tar.gz" -C data files
if [[ -f docs/eval_numbers.json ]]; then
  cp docs/eval_numbers.json "$backup_dir/eval_numbers.json"
fi
printf 'Saved database and evaluation backup to %s\n' "$backup_dir"
