# Contributing to Fundthesia

For a bug report, include the steps to reproduce it, the expected result, and what you saw. Remove tokens, private workspace data, and personal details from logs and screenshots.

## Development setup

Follow the [quickstart](README.md#quickstart) to explore the application. For development, install uv, the PostgreSQL client (`psql`), Node.js, and npm alongside Docker and Make. Start from the repository root with a local `.env` copied from `.env.example`. Keep `LLM_MODE=cache_only` for offline model calls.

### Backend

```sh
make dev
make db
make migrate
make register
make lint
make test
```

The development database uses port 5434. Tests use a separate `frontier_test` database. Check your database settings before running migrations or tests.

### Web UI

```sh
cd ui
npm ci
npm test
npm run build
```

Run `npm run dev` to start the Vite development server. See [local preview](docs/LOCAL_PREVIEW.md) for running against an existing workspace.

## Pull requests

- Explain the problem and how you verified the change. Add a regression test for bug fixes and screenshots for visible changes.
- Keep navigation labels aligned between [the UI](ui/src/product.ts) and [the capability catalog](backend/services/workspaces/settings.py). Preserve existing URLs and record IDs.
- Keep workspace-specific behavior configurable. Label sample data and incomplete coverage clearly.
- Leave credentials, local database exports, and raw recordings out of commits.
