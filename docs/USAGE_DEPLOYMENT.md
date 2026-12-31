# Usage & Cost deployment — 16 November 2026

The local preview at http://localhost:4173 now serves the frozen Usage & Cost release. Workspace admins can open `/w/frontier/admin/usage`; the current demo analyst session correctly receives an admin-access notice. No account roles or credentials were changed for verification.

- API and worker image: `fundthesia-backend:usage-20261116t202554z` (`sha256:e5e5568c61dca6d81eff5b29db30dd148fdd8f32b3f16db6c434f218207d8d5a`), also selected by `fundthesia-backend:ui-preview`.
- UI release: `data/preview-ui/usage-20261116t202554z`, selected through a relative `current` symlink at the project's current location.
- Schema: `0038_usage_cost`. The new image recognizes the previously applied migrations and starts cleanly.
- Frozen source and 763-file manifest: `/tmp/fundthesia-usage-release-20261116T202554Z` and `/Users/abs/Documents/abs/projects/fundthesia/data/backups/usage-deploy-20261116T202554Z/source-manifest.json`. The image's 628 backend source files matched the manifest.
- Database/file backup: `data/backups/20261116T203037Z/`. Prior UI archive and deployment checks: `data/backups/usage-deploy-20261116T202554Z/`.

Both services were gracefully stopped for the frozen backup and recreated. All original columns in 115 application tables matched after startup, and all 50 file bytes matched. Health, configuration, saved feed/book/reports and run APIs return HTTP 200 through the normal frontend. Served HTML and entry assets match the tested release. Deployed usage/settings projections work for an existing administrator's storage scope. Analyst access to usage, calls and settings returns HTTP 403 as intended.

The worker remains cache-only and consumes `interactive,pipelines`. `OPS_WATCHDOG_QUEUE=interactive` routes the existing five-minute watchdog to a consumed queue for budget inbox alerts; no extra housekeeping or external delivery queues were enabled.

Validation: 45 frozen-source backend checks passed; the production UI build passed; 142 UI checks passed and two pre-existing publication stale-draft reload tests failed. Those failures remain recorded rather than represented as a passing full suite. No unit tests or sample seeding ran on the application database.

The previous image (`sha256:eacdd1fe8f2398ca25e82cf6da0e6ce097ae433cfbcaa392885b2f2eeefbf396`) and archived UI are retained, but that old image predates migration 0038. Do not pair it with the upgraded database; use a matching restored database for rollback. Newer working-tree edits are not part of this frozen release.

[Machine-readable deployment record](USAGE_DEPLOYMENT.json). [Usage guide](USAGE_COST.md).
