# Compliance note (GDPR, terms of service, audit)

Scope: frontier-intel profiles AI labs and the **people** who work at them, for an investment manager in Berlin
(BIT Capital). This note is the balancing test and the operating rules the code enforces (ARCHITECTURE §8b).

## Lawful basis and data minimisation

- **Basis:** legitimate interest (Art. 6(1)(f) GDPR). The interest: knowing early about public, work-related
  developments at AI labs that move listed holdings. Necessity: the signals (who left which lab, who co-authors
  with whom, who joined a startup) are the product; there is no less intrusive way to get them.
- **Balancing:** only **work-related, self-published, public** data is kept: papers, repositories, professional
  posts and bios, conference talks. No private life, no contact details beyond public handles, no special-category
  data (Art. 9), no scraping behind logins. People in scope have chosen to publish professionally under their name;
  the processing is what a sell-side analyst does by hand.
- **Information barrier:** public sources only, so there is no path for material non-public information.

## Retention

| Data | Kept | Enforced by |
|---|---|---|
| Raw payloads (`raw_items`, where person data lands first) | 12 months (`RAW_RETENTION_DAYS=365`) | weekly job `ops.retention` → `compliance.apply_retention` |
| Notifications | 180 days (`NOTIFICATION_RETENTION_DAYS`) | same job |
| Insights, alerts, audit log, decision log | kept (hash-chained records of what was decided and sent) | — |

Run it by hand: `uv run python -m services.cli retention [--days N]`.

## Right to erasure: `purge <person>`

`uv run python -m services.cli purge person:<id> --actor user:<you> [--reason ...]`

- Deletes the person's identities and claims, blanks the register node (name → `[purged]`, attributes cleared).
- Writes a **hashed tombstone** (`compliance_tombstones`): salted SHA-256 of the node id, the normalised name and
  aliases, and every `platform:handle`. No clear-text personal data is kept in the tombstone.
- `services.ops.compliance.is_tombstoned(db, node_id=..., name=..., handles=[(platform, handle)])` is the check the
  register loader, identity linking and register discovery call before (re-)creating a person, so a purged person
  is not re-ingested from a seed file or a connector.
- The purge is recorded in the register changelog and the audit log (target = the tombstone group hash).
- Set `TOMBSTONE_SALT` to a private value in production.

## Terms of service per source

Every connector profile in `backend/infra/connectors/profiles/*.yaml` carries a `terms:` entry (all 20). Highlights:
X stores post ids and derived data only (no redistribution of post text); EDGAR requires a declared User-Agent and
≤ 10 requests/second; licensed sources (Crunchbase, NewsAPI, price vendors) are for internal use with no
redistribution of raw records; open-data sources (arXiv metadata, OpenAlex) are CC0.

## Audit

`audit_log` (hash-chained) records every operation call by user and agent, config changes, publishes, exports,
purges and retention runs, so a reviewed decision can be traced to what was shown to whom and when.

## Reviewer mode

A public demo runs read-only users, the pipeline in `cache_only`, and **separate per-day caps** for chat and deep
dive (`REVIEWER_CHAT_DAILY_USD`, `REVIEWER_DEEP_DIVE_DAILY_USD`; `services.ops.reviewer.check_spend`).
