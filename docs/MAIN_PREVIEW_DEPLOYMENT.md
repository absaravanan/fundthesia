# Main preview deployment — 16 November 2026

Current verified release: **Users & access**, deployed on 16 November 2026. Open [the main app](http://localhost:4173/w/frontier/intel) or [Users & access](http://localhost:4173/w/frontier/admin/users). This record supersedes earlier workspace/usage deployment status in the historical notes.

## Release

- Frozen source snapshot: `data/backups/access-deploy-20261116T204324Z/source-manifest.json`, based on main `62e418a` plus the existing app-route correction and the stale-publication reload fix. Backend source and frontend were frozen before validation.
- API and worker: `fundthesia-backend:access-release-20261116t204324z`, also tagged `fundthesia-backend:ui-preview`.
- Image ID: `sha256:56ee2cc8a90e23f218e0cb0fdc2d79d9503439aeb9b4635a12f4febd0d1edfb6`.
- Frontend: `data/preview-ui/access-20261116t204324z`, selected through the relative `data/preview-ui/current` symlink. Served HTML and image markers match the release.
- Database: existing `frontier`, unchanged at `0038_usage_cost`. No new migration, seeding, hydration, initial-admin provisioning, or member edits ran on the main database. Model calls remain cache-only.

This release adds the dedicated Users & access page, research-sidebar and settings links, and access before workspace runtime activation. It includes the additional legacy console user-write authorization checks and the initial-administrator setup command. Existing Usage & Cost and workspace features remain included. A publication conflict now offers Reload saved draft, protects unsaved edits, and resets sharing consent when loading a saved version.

## Validation and preservation

- 32 backend regression tests passed: workspace boundaries/members, initial-admin setup, and usage accounting. Tests ran only on `frontier_access_tests_20261116t204324z`, never the main database.
- All 150 UI tests across 33 files passed for the frozen release. TypeScript and production build passed. Two pre-existing publication recovery failures were corrected before deployment.
- A frozen-source migration rehearsal on restored `frontier_access_rehearsal_20261116t204324z` preserved all 120 table checksums. Authenticated administrator HTTP checks passed for configuration, member directory, console users, usage/settings, feed, reports and runs. The temporary verification token existed only in this restored copy.
- Main API/worker were stopped before the final backup. All 120 public database tables and 51 saved files matched exactly after API startup and the immediate post-worker snapshot. A later check changed only worker registration (`procrastinate_workers`); all saved application data and files still matched. Records remained 74 insights, 2 conversations, 6 chat messages, 86 evidence records and 246 configuration records.
- Deployed read probes passed for configuration, feed, book, reports, runs and conversations. Analyst access to member and usage APIs correctly returned 403. Browser reload and navigation verified the new Users & access screen and its analyst-only restriction. Administrator write flows were tested in the isolated test database; main memberships were not changed for verification.

Machine-readable evidence: [MAIN_PREVIEW_DEPLOYMENT.json](MAIN_PREVIEW_DEPLOYMENT.json). Backup, logs, manifests, rehearsal and before/after checks are in `data/backups/access-deploy-20261116T204324Z/`. Browser evidence: [deployed access screen](users-access-deployed-20261116.png).

## Backup and rollback

Frozen main database: `data/backups/access-deploy-20261116T204324Z/frontier.dump`; file assets: `files.tar.gz`; previous frontend: `ui-before.tar.gz`. SHA-256 values and a verified dump inventory are saved alongside them.

Previous matching release: `fundthesia-backend:before-access-20261116t204324z` (the Usage & Cost image) and frontend `data/preview-ui/usage-20261116t202554z`. Both use schema 0038. To roll back software, stop API/worker, reselect that frontend, retag the retained previous image as `fundthesia-backend:ui-preview`, then recreate API/worker using `docker-compose.preview.yaml`. Preserve all data writes since deployment; do not restore an old database for a software-only rollback. Restore backups only into a separate empty database if recovery is required. Never remove the persistent volume.

## Runtime cleanup and ongoing source work

At the user's request, all unrelated running Docker containers were stopped, including Ather, Stories and old Fundthesia previews/workers. Their containers and volumes were retained. The temporary release-validation container was removed. Only `frontier-intel-postgres-1`, `fundthesia-ui-api` and `fundthesia-preview-worker` remain running: one application stack requiring three containers.

Concurrent navigation/layout source work began after the release freeze and is **not** included in this deployment. It remains untouched in the checkout and requires its own validation and matched release. The excluded-file list is `data/backups/access-deploy-20261116T204324Z/newer-source-excluded.json`. Ordinary builds in `ui/dist` do not replace the selected main release. Use `bash scripts/start-preview.sh` to reuse the matched pinned assets.


### Personal preferences fix — 16 November 2026, 21:11 UTC

The API and worker now use `fundthesia-backend:preferences-fix-20261116` (also tagged
`ui-preview`), derived from the access release with only the preferences router and
its registration added. The missing route caused the personal preferences page to
return 404. Authenticated GET now returns 200 and the signed-in browser renders the
form. Five isolated regression checks pass, including saving and write restrictions.
Health/feed probes and pinned-preview startup validation pass. Schema remains
`0038_usage_cost`; frontend assets are unchanged. Selected UI assets are
`data/preview-ui/preferences-fix-20261116t211145z`, with the matching backend marker.

Backup: `data/backups/20261116T211145Z`. Rollback: retag
`fundthesia-backend:before-preferences-20261116` as `ui-preview`, select
`access-20261116t204324z` for `data/preview-ui/current`, and recreate API/worker
using `docker-compose.preview.yaml`. No database restore is needed for this route-only fix.
Newer unrelated working-tree changes remain excluded.


### Directory compatibility fix — 16 November 2026, 21:18 UTC

API and worker now run `fundthesia-backend:directory-fix-20261116` (also `ui-preview`),
derived from the preferences fix with only `services/workspaces/capabilities.py`
updated. Enabled legacy Directory (`labs`) now permits its shared subjects
(`entities`) surface. This matches the new Directory navigation without changing
saved workspace settings. Disabled Directory and unrelated features remain blocked.
Four isolated capability tests pass; deployed collection/detail/preferences GETs
return 200. Schema remains 0038 and UI assets are unchanged; pinned assets select
`directory-fix-20261116` with the matching backend marker.

Backup: `data/backups/20261116T211754Z`. Rollback uses
`fundthesia-backend:before-directory-20261116`, the previous UI selection
`preferences-fix-20261116t211145z`, and API/worker recreation. No schema change or
data restore is required.
