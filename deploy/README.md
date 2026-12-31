# Fundthesia deployment

Deploy to your own host and configure your HTTPS hostname in the reverse proxy.
For a local demo, use `make demo` from the repository root instead.

Use `docker compose -f docker-compose.production.yaml` from the repository directory.
The dedicated project owns its own PostgreSQL volume. Only UI port 5180 is bound to loopback;
Nginx terminates HTTPS. Other applications on the host remain independent.

Create `.env` with random hexadecimal POSTGRES_PASSWORD, DEMO_TOKEN, REVIEWER_TOKEN,
ADMIN_TOKEN, and JWT_SECRET_KEY values before starting. Restrict it to mode 600; never commit it.
These are private token-based accounts: the standard public demo/reviewer tokens do not work.
The service starts from the sanitized bundled research and uses hash retrieval fallback.
Set `LLM_MODE=live` in the private VM `.env` to enable on-demand model calls.
The worker consumes on-demand research queues with concurrency 1.
Periodic scheduling is explicitly disabled and connector/scheduler queues are excluded.
Imported source connections remain disabled; do not reconcile or activate their schedules.
Existing model budgets remain enforced ($5/day and $100 total at activation).

First installation:

```sh
docker compose -f docker-compose.production.yaml build
docker compose -f docker-compose.production.yaml up -d --wait postgres
docker compose -f docker-compose.production.yaml run --rm --no-deps api python -m data.hydrate
docker compose -f docker-compose.production.yaml up -d --wait
```

Hydration verifies database and evidence archive hashes and refuses an occupied database.
Never rehydrate on upgrades. Pull a reviewed commit, back up, rebuild, and start the stack.
Back up PostgreSQL with `pg_dump -Fc` and copy `data/files` and the protected `.env` off-host.
A rollback crossing schema changes requires restoring the matching database backup into a
separate volume; merely replacing the image is insufficient.

Include `fundthesia.nginx.conf` inside the existing domain HTTPS server block.
Validate with `nginx -t` before reload. The existing domain certificate is reused.
Keep secure cookies enabled. Verify `/health`, login, reports and evidence through HTTPS.
