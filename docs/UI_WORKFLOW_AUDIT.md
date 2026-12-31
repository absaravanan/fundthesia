# Browser workflow audit

Updated 16 November 2026. Goal remains active: the checks below do not prove every app workflow works.
Browser mutations run against the isolated `frontier_e2e` database and API on port 8002; the normal preview uses
`frontier` on API port 8001. Unit tests use `frontier_e2e_unit`, separately from both browser databases.

## Verified interactions

| Workflow | Evidence / outcome |
|---|---|
| Chat → saved answer → run trace → conversation | Browser opened `agr_d82db84e0e2b` from persisted `chat_7a6037ec3b324b149745599ca0123fb5`; backend owner-isolation regression passes. |
| New chat on empty-chat route | Typed an unsent draft, clicked New chat, read actual textarea value: empty. |
| Recents | Collapsed on the chat route, expanded again, opened saved conversation. |
| Copy response | Reproduced clipboard copying raw cache error instead of visible answer. Unified rendered/copied text; browser clipboard now matches visible response, regression passes. |
| Inbox legacy records | Reproduced crash from stored `{href: ...}` links. Added defensive rendering for href/url, hash routes, external sources and malformed data; browser now renders all 12 records. |
| Inbox read / unread | Badge changed 12 → 11 immediately after Mark read, then back to 12 after Mark unread. |
| Inbox archive / restore | Archived Watch confirmed, selected Archived, restored it, returned to Inbox. |
| Legacy notification links | Followed Runs link through `/system/runs` redirect into working `/admin/runs`. |
| Task output → run trace | Opened `smp_bg_01`, inspected persisted result, followed its row's run link to completed `smp_run_19`. |
| Task permissions | Added backend regression: another analyst cannot read/cancel a task; missing task returns 404; owner can cancel. Saved DB result is available even without local summary file. |
| Analyst schedules | Switched account using Custom token: all 22 Run now / Pause / Resume buttons disabled. |
| Read-only watch / inbox | Switched reviewer account: all 19 watch status selectors and Create disabled; inbox has no write actions. |
| Mobile collapsed sidebar | At 390×844, opened drawer after desktop collapse; full labels and account controls visible. Background inert. Shift+Tab wrapped to account menu; Escape closed drawer and restored Open navigation focus. Viewport reset. |
| Search keyboard | Typed Anthropic, pressed ArrowDown before results arrived, Enter opened lab. |
| Manual watch | Created rule, resolved it, confirmed resolved filter. Matching-insight automatic resolution covered by backend regression (fixed unattached-watch null comparison). |
| Replay watch | Replay before creation excluded new E2E rule; return-live restored it. Edits disabled during replay. |
| Admin config | Viewed alert_writer detail in viewport and saved a draft. |
| Schedule operator actions | Paused/resumed Morning notes in isolated database. |
| Documents / Wiki | Created, revised E2E compute notes; compiled wiki mirrored revised content and source ID. |
| File store | Uploaded `/tmp/frontier-e2e-upload.txt`, opened/downloaded; compared bytes successfully. |
| Users | Created E2E viewer in isolated workspace. No invitation sent. |
| Login configuration | Normal preview email and Google options visible after importing Ather settings. SMTP connection/authentication passed without sending a test email. |

## Fixed, awaiting broader browser verification

- Stale lazy-bundle recovery: real cross-build browser check passed (see research browsing follow-up). Broaden recovery/network-failure cases as needed.
- Fund/resource transitions: browser verified old positions disappear immediately during a fund switch; delayed failure regression passes.
- Register candidate decisions and reverts now use an in-page review dialog; browser Cancel/Escape/promotion/rejection/revert verified below.
- Reports, corrections and Markdown exports honor replay cutoff; broader replay coverage pending.
- Search ignores stale responses; detail panels scroll into view; broader query and pagination cases pending.

## Still required

- Broaden feed empty/filter combinations, share, negative feedback and mute persistence. Filter/sort return context, selected-card keyboard navigation, positive feedback and evidence open/close now verified.
- Complete report exports/replay and unusual position/thesis/person empty cases. Basic fund/position/back, thesis scores, lab/person links and report filter/back now verified.
- Complete Filtered rescue and remaining admin editor/pagination cases. Register decisions/cancel/revert, agent draft validation, quick prompts, memory persistence and connector controls verified below.
- Broaden background-job cancellation and retry/resume cases. Basic worker execution, schedule Run now, blocked memo and personal notification now verified below.
- Validate authentication errors and provider flows where configuration permits. Google OAuth needs the Frontier callback registered with its existing client.
- Verify light/dark/system and responsive layouts across remaining workflows.
- Recheck the final production preview after deployment; retain honest distinction between source fixes, unit checks and browser verification.

Current UI regression suite: 37 tests, all passed; production build passed. Targeted task/chat/watch backend workflow
regressions: 3 passed. Combined port/workflow/intel API acceptance: 20 passed. Normal preview API rebuilt/recreated with the fixes.
Screenshot: `inbox-workflow-preview.jpg`.

## Background work follow-up — 16 November

- Added a real preview worker, sharing API database/files. Explicit background tasks/manual schedules use the
  interactive queue; workflow runs/resumes use pipelines. Main database had no pending jobs before activation.
- Browser approval Cancel closed without creating a job. Approve and run showed estimated cost, hid the opaque
  approval token, and linked directly to its created task. Duplicate approval clicks are guarded.
- Browser-created `bg_d56d4eb94bee4107` executed through the worker as an analyst, finished with a clear cache-only
  explanation, and correctly failed its memo checks. The workflow trace is `run_dfa508ab80f34b36`. This is a real blocked run, not a claim that
  paid research was generated.
- Task details poll queued/running/cancel-requested work; terminal details refresh the list. Results show summary,
  dates, cost, error, trace and memo links. Structured data is collapsed; truncated summary JSON is not rendered as
  the main response. Browser exercised task → memo and inbox notification → task.
- Browser Run now for Morning notes created schedule run `35feb58e-3ed5-495a-ab0e-423b46cbb61d`, automatically showed
  succeeded, and opened workflow trace `run_9df8ea3ba5f045f5` (2/2 steps, zero cost).
- Report list now marks blocked `lint.problems` as failed, and the reader shows those problems. Analyst reader hides
  shadow debate sections; operator reader can resolve a stored debate ID into its actual details.
- Regression testing exposed first-use memory-store DDL waiting on its own notification transaction. Moved setup
  before request/task transactions and serialized process-local setup. The formerly hanging thread-notification
  regression now passes. Worker failures propagate to the process supervisor instead of silently hanging.
- Validation: 29 UI tests; production build; 28 backend port/API/task/schedule/notification/preference/wake checks.
  Ruff passed. Normal preview API and worker rebuilt/recreated; API health and fresh worker heartbeat verified.
- Screenshot: `deep-dive-workflow-preview.jpg`.

## Research browsing follow-up — 16 November

- Reproduced Today losing Tier/Window/Sort after opening an insight and browser Back. These controls now live in
  the URL, with type/lab/held filters and selected card. Explicit breadcrumb return also preserves the list context.
  Reports persist type/audience/since; Book persists fund/sort/exposure selection through position detail and back.
- Browser verified high/14-day/recent feed → insight → breadcrumb returns to the same filters. Keyboard j selected
  `smp_ins_05`, o opened it, and browser Back retained that selected card.
- Reproduced Enter on Useful opening the insight instead of submitting feedback. Enter now retains normal button,
  link and summary behavior; approval cards suspend feed shortcuts. Browser confirmed Useful changes to pressed
  while remaining on the feed. Keyboard-opened insights carry their return context too.
- A feed poll response is keyed by filter, replay date and identity, so a late response for a previous view cannot
  supply the New items pill for the current view. (Source fix; broader timed browser race exercise remains.)
- Native date input did not commit the Reports Since filter. Added input-event handling (also manual watch Due);
  browser confirmed Since updates the query, and regression exercises native input events.
- Browser fund change cleared old positions during loading; Aggressive Growth displayed its own published top-ten
  holdings. Technology Leaders IREN detail retained its 8.7% fund weight. Explicit Book return retained fund, ticker
  sort and IREN exposure selection. Exposure map selection was visible in the viewport.
- Opened the stored quote for `ev-smp01-1`. This sample has no source context stored, and correctly says quote only.
  Escape closed the drawer and restored focus to Open evidence. A real stored-context quote still merits browser
  coverage (context highlighting is covered by component regression).
- Reproduced T1 thesis detail claiming 4w/12w zeroes while the list showed 4/1 and 5/2 support/challenge impacts.
  Added the omitted detail scorecards and conviction. Browser verified matching scores in both E2E and deployed
  normal preview. Regression checks matching list/detail and excludes future impacts during replay.
- Browser opened Anthropic KPI points/sources → Chris Olah identity/key-rule profile → affiliation link → Anthropic.
  Annual KPI axes previously read 1 Nov at both ends; now show 1 Nov 2025 and 1 Nov 2026, verified in browser.
- Real stale-build recovery: normal preview tab loaded `/assets/index-BRZ3U33A.js`; after sign-in it automatically
  reloaded `/assets/index-D62EzpMm.js` and rendered 10 feed cards. Navigation to the corrected thesis succeeded.
- Validation: 35 UI tests; production build; 14 focused backend workflow/intel API tests; targeted Ruff pass.
  Normal API and worker rebuilt/recreated. Screenshot: `research-navigation-preview.jpg`.

Additional observed follow-up: older cache-only note bodies still contain a raw abstention code, unlike the newer
memo explanation. Normalize reader/export messaging while retaining a truthful blocked state. Broad replay detail,
metadata chronology and follow-up counts still need a dedicated pass.

## Admin review follow-up — 16 November

The checkout was renamed in concurrent work to `/Users/abs/Documents/ChatGPT/ather/fundthesia`; the UI brand now
reads Fundthesia. Existing runtime container/database names are retained while that rename proceeds.

- Memory: saved `{format: concise, e2e_check: persistent}` for the isolated administrator, reloaded and read it back.
  Invalid JSON was rejected without overwriting saved preferences. Analyst permissions remained read-only here.
- Quick prompts: created E2E prompt: compute risk, found its full text in New chat, clicked it and verified the saved
  conversation contained that exact request. Cache-only abstention was reported truthfully.
- Register: browser console reproduced `prompt() is not supported`; Promote had no usable prompt in the in-app
  browser. Replaced native prompts for decisions/reverts with a labelled, focus-trapped in-page dialog. Cancel and
  Escape do not submit; Escape restores the originating button. Requests are guarded against duplicate submission;
  errors stay in the dialog for correction/retry.
- Promotion previously changed only a candidate flag. The endpoint now creates/links the actual tracked entity,
  identity or channel; validates fields/status/IDs; records provenance; refuses conflicting repeat decisions; and
  makes identical retries idempotent. Channel promotions preserve existing feed URLs and provision their connector
  through reconciliation. Automatic ID collisions require explicit resolution instead of silently linking names.
- Browser promoted Inception Labs → WATCH entry under Labs and people; reverted the add_entity row with a reason →
  audit row REVERTED and entity absent from the tracked list. Candidate review metadata does not falsely block the
  underlying fact's undo. Unsupported/already-reverted actions do not offer Revert.
- Browser rejected Noam Brown only after review; its row disappeared. The Physical Intelligence review was opened
  for the screenshot then cancelled, leaving no pending user action. All these mutations were in frontier_e2e.
- Register tab and entity filters now live in the URL so browsing back into a review keeps the selected context.
- Agents: malformed JSON rejected, invalid trust_tier rejected by schema, restored original config saved as draft
  and the editor closed. No active configuration was published.
- Connectors: disabled/restored OpenAI news through UI. A managed OpenAI blog revealed an imported-data edge case:
  a regenerated channel ID had broken its connection link, so reconciliation could re-enable a paused connection.
  Connector controls now resolve that stable-slug link and persist channel paused/active state. Reconciliation
  refreshes the metadata binding. Browser disabled the managed source; after actual reconciliation the channel was
  paused and connector remained disabled; UI Refresh confirmed No, then Enable restored Yes.
- Backend regressions cover real promotion materialization, identity/channel creation, preserving old URLs,
  idempotency, role guards, missing/invalid inputs, revert eligibility and dependency refusal, plus connector pauses
  surviving reconciliation with stale imported channel IDs.
- Validation: 37 UI tests, production build and targeted Ruff pass. Final combined register/port/workspace/revert regression batch: 27 passed. Screenshot: `register-review-preview.jpg`.

Runtime note: because the concurrent rename has changed Compose project/image/container names, this slice patched
only the verified changed Python modules into the existing frontier-intel-ui-api / frontier-intel-preview-worker
and restarted them. The rebuilt UI is served from the renamed checkout. This avoids creating competing listeners
on 8001/8002 or altering durable database storage during the rename. Source changes are in the checkout for the
next full image rebuild; do not mistake this targeted runtime patch for a newly rebuilt image.

Remaining useful coverage includes library/console request races during slow navigation and account changes,
Filtered rescue, exports and detailed replay chronology. The broad goal remains active.

## Library, request details and Filtered follow-up — 16 November

- Library item opens now ignore responses from older selections and cancelled opens. An explicit loading/cancel
  state replaces the previous item's content while loading. Section/account changes remount the editor, clearing
  its selection, draft and pending searches. Slow content-search results are discarded after the query changes,
  after successful saves/uploads and on leaving the section. Empty title filters explain that no titles match.
- Request details now associate loaded messages with the selected conversation using a request generation guard;
  closing, switching requests or leaving the section invalidates old responses. Message fetch errors stay visible
  in the detail panel. User access editor state is keyed by the selected user rather than carrying over between rows.
- Regression tests deliberately complete requests in reverse order and after cancellation/close, asserting that
  the wrong item's body or another conversation's messages never appear. Content-search tests complete an old
  query after the user changes it. These races were verified by deferred component tests, not browser throttling.
- Browser verified the empty library search message, reopening the stored revised document and viewing a request's
  messages and trace link in the isolated admin console.
- Filtered insight links incorrectly used the display string `insight:ID` as the route ID. The API now exposes
  unit kind/ID separately; the UI builds correct detail links and accepts the legacy display format too.
- Rescue records a validation label only; page copy now says so instead of promising an automatic pipeline rerun.
  Pending clicks are deduplicated. The backend locks the row, preserves the first reviewer/time on repeat rescue,
  returns 404 for missing rows, and bounds the list limit. Read-only accounts remain denied.
- Browser rescued story:sto_5b61f12e8bdf4515 and saw the saved `USER:E2E-ADMIN` label. Followed an actual corrected
  insight link to ins_1ad71b96c87f44bc and read its published claim, sources and stored engine trace successfully.
  All browser mutations were in frontier_e2e. Screenshot: `filtered-rescue-preview.jpg`.
- Validation: 41 UI tests across ten files, production build, eight backend UI workflow tests and targeted Ruff pass.
  Only the two changed Filtered Python modules were patched into the existing normal API; E2E runs current source.

Remaining coverage includes report exports, detailed replay chronology, more cancellation/retry flows and wider
mobile/appearance checks. The broad browser audit remains active.

## Report exports and replay detail — 16 November

- Downloaded the blocked Investment note 2026-11-16 through the browser. The original Markdown contained only
  title and raw cache-only abstention, losing the reader's blocked status and six failed checks. Exports now include
  status, creation timestamp, audience and the failed research checks. Reader/latest-note/export share a readable
  explanation when an old report body contains the raw cache-miss marker; stored research is not rewritten.
- Browser downloaded the corrected Markdown and read the actual downloaded file back: all six checks and blocked
  status were preserved. Files are in Downloads as Investment_note_2026-11-16.md (before) and the (1).md copy (after).
  Screenshot: report-export-preview.jpg. Invalid report `since` values now return 422 rather than a server exception.
- Insight detail replay now filters revisions by availability, debates by creation time, follow-ups by creation time,
  story markers by their timestamp and source membership by available/fetched/joined timestamps. Forecast reliability
  excludes decisions settled after the selected date. Revisions display their availability date consistently.
- Future follow-up resolutions display as open in detail and the Today rail. The rail excludes catalysts created
  after the replay date. Report sections also omit a referenced debate created after the replay date.
- Browser used deliberately labelled audit_replay_* fixtures only in frontier_e2e: live showed a later correction,
  second timeline marker and two follow-ups; replay at local 2 Nov 00:00 hid the later correction/marker/condition and
  showed the original condition open. Back to live restored the later records and confirmed status. Relative age now
  uses the replay clock (23h in this check), rather than the current wall clock (15d). Screenshot: replay-detail-preview.jpg.
- Validation: 17 backend tests across replay/API/UI workflows, targeted Ruff, all 41 UI tests and production build pass.
  Normal preview API received only the inspected changed modules and restarted successfully; E2E uses current source.

Replay checks are not yet exhaustive: share links still omit global replay context, mutable source context/lineage
needs further scrutiny, and full status history cannot be reconstructed for records edited/reopened without versions.
Print/PDF, broader background cancellation/retry, mobile/theme coverage and other outstanding cases remain pending.

## Shared views, sign-in returns and cancellation — 16 November

- Insight share links now encode the replay timestamp and audience lens. An explicit `as_of=live` prevents the
  recipient's saved replay state from changing a live shared view. Opening a link applies its context before the
  first research request. Replay/audience controls update URL context while preserving unrelated filters; exit
  writes live mode, so reloading an old shared URL after exiting does not silently reactivate its replay date.
- Links discard only the evidence-drawer parameter, using URLSearchParams rather than string replacement that
  could leave a broken query delimiter. Other query parameters and fragments survive.
- Protected routes retain the intended destination on sign-in, including query and fragment. Token/email sign-in
  return there. Google callback uses the stored destination through the same code path; actual Google provider
  login remains unverified. Unsafe external/backslash/control-character paths and login loops are rejected.
- Browser copied the actual replay share link and pasted it into Search to verify its text. Opened that copied
  URL in a fresh tab after switching the original tab to live/investment: the new tab restored replay/AI-team,
  showed only the older timeline/condition, and hid the later revision. Signed out, followed the same protected
  link, signed in with the isolated admin token, and returned to that same insight/replay/lens. Screenshot:
  shared-replay-signin-preview.jpg. Returned the test view to live/investment afterwards.
- Task cancellation clicks now deduplicate pending requests, disable the action and distinguish a raced task
  that already finished. Backend repeat cancellation of running work keeps cancel_requested and the first request
  timestamp until the worker acknowledges cancellation; it no longer falsely stamps the task cancelled/finished.
- Browser cancelled audit_cancel_queued from the list, then opened its details and verified cancelled status,
  finished timestamp and no remaining Cancel control. Only the named isolated task in frontier_e2e was mutated.
  Screenshot: task-cancel-preview.jpg. Timed-out tasks now show the failure icon/style rather than a waiting dot.
- Validation: 52 UI tests across 11 files, production build, nine backend UI workflow tests and targeted Ruff pass.
  The normal API received the inspected runner cancellation change and restarted. Its worker was not restarted:
  three active rows were present, and the user-facing cancellation endpoint runs in the API. Worker code will pick
  up the source change on the next full deployment.
- Browser handoff is now tab 5 (`sharedViewTab`), at cancelled task details. Former tab 4 (`e2eTab`) was closed;
  do not use its stale handle. Normal production preview tab 3 remains a deliverable.

Still pending: print/PDF, source-context/lineage chronology, complete edit/reopen histories, run resume/retry and
wider responsive/appearance coverage. The broad workflow goal remains active.

## Run resume, live progress and mobile navigation — 16 November

- Run live progress previously emitted only newly inserted step rows, missing later status/output changes to the
  same row. SSE now compares each step payload and emits changes with fan indexes. Missing streams return 404.
  The UI handles step/step_start/step_end, keeps fan instances separate, polls active runs every three seconds,
  and offers Refresh to reconnect. Completed runs no longer retain an obsolete stream-disconnected warning.
- Run viewers remount by run/account so the prior event history cannot remain under a different run or account.
- Resume now checks existence and resumable status, locks/claims the row as queued once, clears stale end/error
  metadata and enqueues on the interactive queue with per-run locks. Queue failures restore the previous status,
  error and timestamp. Missing cancel targets return 404. UI mutation clicks are guarded while pending.
- Resume workers lock the row and skip a queued resume that was cancelled before execution. Exceptions before graph
  execution now persist failed status/error/end time instead of leaving a phantom queued row.
- Browser recovered audit_resume_checkpoint using a REAL Postgres checkpoint. The fixture first ran the existing
  morning-note preset in frontier_e2e with cache-only models, then simulated an interruption after its final saved
  checkpoint. UI Resume queued the real worker job (356); the run automatically returned to succeeded, kept its two
  completed steps and zero model cost, cleared its old error, disabled Resume and displayed step/run_end events.
  This verifies recovery after a final saved checkpoint; interruption in the middle of a multi-step run still merits
  a separate browser test. Screenshot: run-resume-preview.jpg.
- Mobile report reader, evidence drawer and light-theme report list were checked at 390×844. The evidence drawer
  fit the viewport, retained its source-missing explanation and restored the exact citation button's focus on Escape.
  Report table overflow stayed inside its scroll region; document width remained 390px. Theme restored to dark.
- Found and fixed a mobile navigation dead end: selecting the current sidebar page left the drawer open. Widening
  the window could leave main content inert/focus-trapped although the mobile scrim had disappeared. Sidebar links
  now close the drawer even on the same route; crossing 901px dismisses it; mobile Search dismisses navigation before
  opening the search dialog. Browser verified all three paths, including actual OpenAI search results/focused input,
  then restored desktop 1280×720. Screenshot: mobile-search-preview.jpg (also mobile-evidence-preview.jpg).
- Fixed a test wait that mistook the evidence drawer's transient Loading status for its final source-missing status;
  it now waits for the warning text. jsdom modal-focus tests supply visible rectangles, matching actual browser layout.
- Validation: 58 UI tests across 13 files, production build and targeted Ruff pass. Combined run/UI/replay backend
  batch: 14 passed; final targeted run batch after metadata clearing: three passed.
- Runtime: confirmed the normal job queue had no executing jobs (only nine todo jobs), then patched the inspected
  run API/engine/task modules and restarted API and preview worker. This also loaded the previous runner cancellation
  correction in the worker. E2E API/worker were restarted with the current source before real checkpoint recovery.
- Print/PDF remains unverified. Clicking it blocked CDP interactions while the page still exposed its AX/screenshot;
  no JS dialog was reported. The native Codex print sheet could not be inspected because app control is disallowed.
  The affected temporary tab was closed and independent browser checks continued in a fresh tab. No printing success
  or exported PDF is claimed, and no security restriction was bypassed.
- Current browser handoff is tab 6 (`auditMobileTab`), Reports at desktop width/dark theme. Tab 5 (`sharedViewTab`)
  was closed during print recovery. Normal preview tab 3 remains a deliverable. Do not reuse stale tab 4/5 handles.

Outstanding coverage includes native print/export verification, source/lineage chronology, edit/reopen histories,
mid-run checkpoint recovery, multiple-attempt step counts and remaining responsive/admin flows. Goal remains active.

## Saved evidence, source chronology and attempt history — 16 November

- Evidence drawer and lineage now resolve immutable source revisions known at extraction, matching the pinned
  content hash/text digest. They no longer pair an old quote with the latest refreshed SourceItem metadata/raw ID.
  A valid saved quote snapshot remains usable as context. Legacy offsets must match the stored quote; bad offsets
  are relocated safely or context is withheld. Corrupt snapshot spans are rejected instead of throwing.
- Replay omits future/undated parent lineage and future raw metadata. If the original source version cannot be
  recovered, the UI says so explicitly, retaining the evidence value rather than substituting current text.
- Browser fixture audit_context_insight first captured original text/title/URL/raw on 1 Nov, then refreshed the
  source on 4 Nov with a different title, URL and 900 MW claim. Clicking its real citation in live and replay on
  2 Nov showed the original 500 MW quote highlighted in its original surrounding text, original source title/URL
  and audit_context_raw_original. It did not expose refreshed bytes. All fixture writes were in frontier_e2e.
- Browser found full SHA-256 evidence IDs overflowing the mobile drawer (389px viewport / 513px content). Added
  word wrapping and a non-shrinking close button; repeated measurement was 389px / 389px. Screenshot:
  pinned-source-mobile-preview.jpg. Restored desktop/live after verification.
- Run detail and live events now select the latest attempt per step/fan index, keeping older failures in expandable
  detail.previous_attempts. Graph status uses deterministic attempt ordering. This fixes misleading completion counts
  and old failure colours after resume. Browser audit_attempt_history showed succeeded, 1/1 steps and 7 outputs;
  expanding detail retained the earlier failed attempt/error/timestamps. Screenshot: run-attempt-history-preview.jpg.
  This is a labelled stored-attempt fixture, not a claim that mid-run checkpoint recovery was newly browser-tested.
- Validation: 61 UI tests across 14 files and production build pass. Final focused backend evidence/run/API batch:
  14 passed; targeted Ruff passed. A wider evidence batch exposed test_footnotes_strip_unknown_ids, which already
  appears with the same failure in ATHER_PORT_BASELINE_TESTS.txt and ATHER_PORT_FULL_TESTS.txt. It was not silently
  changed or treated as passing; the focused service rerun explicitly deselected it (12 passed, one deselected).
- Normal API deployment briefly restarted unsuccessfully because concurrent publishing changes in insights.py
  imported db.publication_models, absent from the existing running image. Restored a runtime-only copy containing
  our evidence/replay changes without those not-yet-deployed publishing imports/endpoints; repository publishing
  work remains intact. Normal /health and actual /api/intel/evidence/ev-smp02-3 returned 200 afterwards, and the
  normal browser thesis view remained usable. Inspected source snapshot dependencies/table existed before patching.
  Current normal runtime copy is /tmp/fundthesia-insights-runtime.py; a full image deployment must include publishing
  dependencies and its migrations together rather than blindly copying the current insights.py into the old image.
- Parallel checkout work added Drafts & reviews / publishing UI during this slice. Preserve it and audit those new
  flows against the corresponding updated backend. Existing normal preview image does not yet contain that feature.
- Current handoff remains tab 6 (auditMobileTab), audit_attempt_history, desktop/dark/live; normal tab 3 deliverable.
  Browser auth tests should move to http://127.0.0.1:5174 before the next sign-in test: using localhost for both test
  and normal API proxies shares the fi_session/fi_csrf cookie names across ports. Normal demo bearer access remained
  valid, but separate test hosts will avoid replacing any cookie-based preview session in future auth checks.

Goal stays active: new publishing flows, native print/PDF, full edit/reopen histories, mid-run recovery, baseline
footnote behavior/tests and remaining responsive/admin paths still require review and verification.


## Draft publication and complete preview upgrade — 16 November

This section supersedes the previous temporary normal-runtime patch and undeployed-publishing notes.

- Fixed the evidence picker's HTTP 500: JSONB quote values now use a valid root-text expression. Candidate
  quotes respect source availability/deletion and workspace/user visibility; normalized apostrophes and
  whitespace remain searchable. Added real database regression tests for search and private ownership.
- Draft list requests now discard late responses after changing accounts or review views. Review mode persists
  in the URL, and changing account/view unmounts the old editor. Failed list loads no longer imply an empty list.
- Saved selected evidence stays visible and removable when a later search does not match it. Missing selected
  evidence is explained. Saving shows explicit feedback, and Escape/backdrop/Close cannot discard an in-flight save.
- Browser tested in frontier_e2e: created a private draft from a synthetic public announcement, saved/reopened it,
  retained its selected quote across unrelated searches, verified, published and opened its shared insight.
  Published test insight: ins_c6d8150988404a51. A second saved private draft with an unsupported summary failed
  verification and kept Publish disabled. No private user research was shared. Screenshots:
  published-insight-preview.jpg and blocked-draft-preview.jpg. Independent-reviewer browser acceptance remains open.
- Built the complete fundthesia-backend:ui-preview image. Restored a normal database dump into the isolated
  frontier_preview_check_20261116_1138 database and rehearsed migrations from 0015 through 0020_register_features.
  Original-column checksums matched for 114/117 original tables. The only changed tables were migration metadata,
  connection ownership backfill and the missing-source coverage gap record; original saved-data counts were retained.
  Private backups and row checks: data/backups/ui-workflow-20261116T1138/.
- After stopping the former API/worker and making frontier-final.dump, migrated the normal frontier database
  through the rehearsed head. Normal services are now fundthesia-ui-api and fundthesia-preview-worker with the full
  current image and correct checkout data/docs mounts. Old frontier-intel API/worker containers remain stopped.
  Health, signed-in identity, feed, saved thesis, insight, knowledge, drafts and workspace configuration returned 200.
  The normal browser retained the saved thesis scores and opened Drafts. Screenshot: upgraded-preview-drafts.jpg.
- Startup and backup scripts now locate the existing physical Postgres volume/container across Compose project
  renames. Running start-preview.sh rebuilt the UI, reused the API/worker and existing port 4173. A real backup
  succeeded in data/backups/20261116T105428Z; only the original Postgres container owns the normal volume.
- Validation: final UI run passed 66 tests across 16 files; production build, shell syntax and targeted Ruff pass.
  Eight publication database tests pass. Expanded workspace/storage/publication/register/Ather/API/evidence/run
  database batch passed 58 tests. Existing broader-suite baseline failures are not represented as passing.
- Browser handoff: normal tab 3 shows Drafts as the known demo analyst; isolated tab 7 uses 127.0.0.1:5174 with
  the synthetic admin account. Tab 6 was closed. Keep normal localhost and isolated 127.0.0.1 sign-in cookies apart.

Goal remains active. Remaining coverage includes independent review, correction/retraction controls, cross-tab
account changes, duplicate quote candidates, native print/PDF, full edit/reopen histories, mid-run checkpoint
recovery, baseline footnotes and wider responsive/admin flows. Live provider research and Google sign-in are
not newly verified; the preview remains cache-only.


## Cross-tab accounts, independent review and revision actions — 16 November

- Reproduced a privacy bug with two real browser tabs: changing from e2e-admin to e2e-analyst in one tab
  left the other showing the administrator's private drafts. AppProvider now listens for shared account
  preference changes, clears identity/configuration/workspace/toast state and closes the authentication gate
  while rechecking the new identity. Private views and their pending requests/streams unmount through that gate.
  Browser verification included an open, unsaved administrator draft: switching the other tab removed the
  editor and old private list. Signing out subsequently sent both tabs to Sign in.
- Enabled required review only in frontier_e2e configuration revision 2. As e2e-analyst, created a draft from
  the existing synthetic public announcement, verified, submitted, withdrew back to editable/private, then
  resubmitted. As independent e2e-admin, opened the review inbox and approved it. The selected claim/quote
  appeared, with no source chat exposed. Published result: ins_291c72e1d4b9400a.
- Browser review revealed that a correction looked like an ordinary new insight. Draft editors/reviewers now
  see the original revision number, replacement/history explanation and a link to the original insight.
  Pending mutations also prevent that link from navigating away. Screenshot: correction-review-preview.jpg.
- As the original analyst, proposed and verified a narrower supported claim; the independent administrator
  approved it. Result ins_1f0d1acaf5914bc1 showed revision 2 / correction and retained revision 1 in history.
- Publishing a retraction originally left the reader on the former Published revision. It now navigates to
  the returned retraction ID. Historical insight pages show a notice and link when a newer correction or
  retraction is available. Browser verified the notice on the corrected revision after its retraction
  (ins_0f7e8e01cab14f53), and then verified automatic navigation by retracting the prior synthetic audit
  publication ins_c6d8150988404a51. New head ins_beb41b97d7a343aa visibly showed RETRACTED and its public test
  reason, with the previous revision retained. Screenshot: retraction-preview.jpg.
- All publication/retraction writes here used synthetic public evidence in frontier_e2e. No normal database
  research was published, retracted or modified. The E2E required-review setting is intentionally retained
  for subsequent review tests. Earlier synthetic published artifacts are now retracted rather than deleted.
- Validation: 70 UI tests across 18 files pass. Added regressions for cross-tab identity changes/sign-out,
  clearing private editor state, correction context, historical-retraction notices and retraction navigation.
  TypeScript and Vite production build pass, output /tmp/fundthesia-ui-audit-20261116.
- Deployment: these latest frontend changes are verified on the isolated dev preview at 5174. Its old API
  process was restarted against current source, migrating frontier_e2e through 0024_chat_approvals. Migration
  0024 appeared during the first restart; startup correctly failed on missing chat ownership columns, and
  the next start applied it successfully. Concurrent source work has since added 0025_private_background.
  Do not assume the E2E database/worker already includes 0025 or use it to claim private background acceptance.
  Normal frontier remains at 0020 with its matched prior complete image/UI. Do not replace its UI with the
  new workspace-routing build until the matching backend migrations/image have been rehearsed and deployed
  together; /api/auth/me is a new identity-bootstrap endpoint absent from that prior normal image.
- Browser handoff: isolated tab 7 is signed out at /w/frontier/login; temporary tab 8 was closed. Normal
  deliverable tab 3 was retained unchanged. Screenshots also include reviewed-insight-preview.jpg.

Goal remains active. Next acceptance work includes coherent normal deployment of the newer workspace changes,
remaining private background/execution isolation, duplicate evidence choices, native print/PDF, full replay
edit/reopen histories, mid-run checkpoint recovery, baseline footnotes and remaining responsive/admin flows.


## Private research, personal watches and normal deployment — 16 November

- Real browser reproduction: an analyst's background task was hidden from a different account, including an
  administrator, but its linked workflow trace and research memo still returned 200. Added ownership inheritance
  for WorkflowRun, StepRun, ItemStage and Product. Canonical task references govern access; legacy reverse links
  are checked without the task ORM filter concealing another owner. Missing references and conflicting legacy
  owners fail closed. Alias reads, identity-map hits, update/delete statements and derived writes are covered.
  Agent-launched workflows without a BackgroundTask also stay with their recorded initiating user. Task bindings
  and workflow ownership cannot be stripped through ordinary updates.
- Report details and Markdown metadata now identify personal research as private. Report audience labels use the
  workspace configuration and preserve unfamiliar audience names. Task pages explicitly describe personal tasks.
- Found a second derived-content path: deep dives stored debates in shared insight state and could add shared
  cruxes/forecast records. Migration 0027_private_debates adds debate visibility/ownership, backfills personal
  owners from retained report/run/task provenance and quarantines unattributed or ambiguous personal debates.
  Personal reviews no longer update the shared debate pointer, tier, follow-ups or decision ledger. Shared insight
  readers select the latest eligible workspace debate and do not expose private debate references. Report readers
  withhold embedded debate copies when the referenced record is unavailable. An analyst can read their own private
  debate in their private memo; ordinary shared shadow measurements keep their existing role restriction.
- Fixed inherited execution identity: omitted child-agent principals previously defaulted to SYSTEM. A child called
  within an actor scope now resolves that actor's current workspace membership and account restrictions instead.
  Explicit principals and standalone internal calls retain their contracts. An actor-free job in another workspace
  must provide an explicit service principal rather than falling back into Frontier. Regression includes a read-only
  viewer in a different workspace; the final six execution-context checks passed after that additional guard.
- Browser research flow was exercised before and after the changes. Final task bg_3f0d93e234f34e6e produced run
  run_6d040db8d22c4a2e and private memo prd_12bee7e0d5164242. It truthfully failed research checks because the preview
  has no cached response, with $0 cost. All ten agent threads created during that run belonged to e2e-analyst in
  Frontier. The shared insight's debate reference/tier and follow-up/decision counts matched before and afterward.
  Owner trace/memo access succeeded; the other account's task, trace, report and Markdown access returned 404.
  Screenshots: private-task-report-preview.jpg and private-debate-report-preview.jpg.
- Found and browser-reproduced another same-workspace privacy defect: an administrator could see an analyst's
  personal Watch rule and its edit controls. FollowUp now enforces its existing optional owner: owner-null pipeline
  follow-ups remain shared; personal rows stay with their owner across lists, insight/rail queries and mutations.
  The Watch UI distinguishes Private/Shared rows and labels new rules as private. Pending creation disables the
  form and prevents duplicate submissions. Browser verified the synthetic rule disappears for the other account,
  remains editable for its owner and appears in Expired after an owner status change. Screenshot: private-watch-preview.jpg.
- Browser Markdown download acceptance remains unverified. Automatic browser approval rejected the download because
  file-download access for the isolated localhost origin was declined. No alternate browser/API download workaround
  was attempted. Automated export authorization/content tests passed independently. Native print/PDF is also still
  unverified for the previously documented app-control limitation.
- Final release checks: 69 targeted backend tests passed (158.73s), spanning private outputs/watches, workspace
  execution/storage/cache/files, publication, Ather adapters, API/evidence/run behavior, workflow engine and the
  existing shared shadow-debate check. Earlier focused final ownership batch: 13 passed. UI: 73 tests across 19
  files pass; TypeScript/Vite production build, targeted Ruff and git diff --check pass. The wider backend baseline
  failures remain separately documented and are not represented as passing.
- Rehearsed the full 0015 -> 0027 migration chain against frontier_privacy_rehearsal_20261116, restored from the
  frozen normal backup. Original-column checksums matched for 112 of 117 original tables. Changed tables were only
  alembic_version, connections, coverage_gaps, notifications and schedules. The latter two retained every original
  non-workspace field; their differences were ownership backfills. Private results:
  data/backups/ui-workflow-20261116T1138/privacy-head-row-checks.json. The complete new backend image served the
  restored database at 8003, and the compiled production UI at 4175 displayed the original T1 scores correctly.
- Deployed that matched image/build to the NORMAL preview after confirming no active jobs/chat turns and making
  backups. Normal frontier is now 0027_private_debates; fundthesia-ui-api and fundthesia-preview-worker use the
  promoted fundthesia-backend:ui-preview image. All nine changed backend modules matched the deployed image byte
  for byte. Fourteen normal API probes returned 200. The worker started on interactive,pipelines. Preserved counts:
  insights 74, conversations 2, chat_messages 6, evidence 86, configuration objects 246. Normal browser redirected
  the legacy address into /w/frontier, retained T1 4w=4/1 and 12w=5/2, and displayed all seven personal watches plus
  seventeen shared follow-ups. Screenshot: privacy-upgraded-normal-preview.jpg. No synthetic test research was
  created in the normal database.
- New backup: data/backups/20261116T115411Z/, including frontier.dump, frozen frontier-final.dump, files/evaluation
  archives and ui-before-private.tar.gz. Previous image retained as fundthesia-backend:before-privacy-20261116; it
  must only be used with a matching restored database, not started against the migrated schema.
- Temporary API 8003 and UI 4175 were stopped after validation; the API container was removed. The restored
  rehearsal database remains for audit. E2E API/worker are on source/schema 0027. Browser handoff is normal tab 3
  at T1 and isolated tab 7 at the analyst's private memo; temporary tab 9 was closed.

Goal remains active. Remaining acceptance includes second-workspace creation/switching and generic runtime gates,
private-watch automation across multiple owners, full edit/reopen/replay histories, interruption in the middle of
checkpointed runs, duplicate evidence candidates, native print/download acceptance, baseline footnote behavior,
live-provider authentication/research and the rest of the responsive/admin matrix.

## Workspace settings and directory acceptance — 16 November 2026

- Created isolated workspace `ws_ab39e757b9dc441f` (slug `e2e-credit-audit`), renamed it to
  “E2E Credit Research revised”, and published configuration revisions through 5. Its configured audience is
  `credit`, feed is disabled and landing view is `entities`. Runtime readiness remains false.
- Reproduced a two-tab stale-edit failure. A rejected draft save now retains local text, disables stale controls
  and exposes Reload shared settings. Browser-verified recovery loads the other tab's latest published revision.
- Audience identifier edits keep the default reference synchronized; removing the default chooses a remaining
  audience. The last audience cannot be removed, and new identifiers stay unique after removal.
- Added a Landing view selector. Disabling the landing view selects another enabled view; the final view cannot
  be disabled. Browser-verified successful save, preview, publish and reload after these changes.
- Structured validation errors now show the field path/message without rejected input contents. Browser verified
  `settings: default_audience must reference a configured audience` for an invalid advanced draft.
- Browser verified workspace archive/restore preserving active revision 5, directory navigation, workspace picker
  switching and the generic setup gate without Frontier insight links. No normal research data was created.
- Read-only administrators no longer see a misleading Restore action. Directory metadata includes effective
  read-only status; backend tests verify restore denial and writable-owner recovery.
- At 390 × 844 the settings page has no horizontal overflow. Temporary viewport was reset. Evidence:
  `workspace-settings-preview.jpg`, `workspace-settings-mobile-preview.jpg`, `stale-workspace-settings-preview.jpg`.
- UI: 78 tests across 19 files pass; TypeScript/Vite build passes. Backend: focused workspace/generic runtime
  17 passed; release regression suite 91 passed; checkpoint checks 2 passed; latest wake checks 3 passed.
  Wake tests bind the real execution actor and verify another user's hidden thread never runs.
- Rebuilt the backend after detecting concurrent checkpoint changes in the first staged image. Rehearsal API
  8003 passed health, authentication, configuration, feed, thesis and watch probes on migrated clone schema 0028.
- Deployed the matched frontend/backend to normal 4173/8001 after draining work and taking the frozen backup
  `data/backups/20261116T123303Z/frontier-final.dump`. Normal schema is 0028; worker consumes interactive,pipelines.
  Seven final API probes returned 200. Current workspace API, runner, service identity and migration hashes match
  deployed image. Browser retained T1 scores 4w=4/1 and 12w=5/2 and disabled settings editing for the analyst.
  Normal counts remain insights 74, conversations 2, chat_messages 6, evidence 86, config_objects 246.
  Screenshot: `workspace-upgraded-normal-preview.jpg`. Previous image: `fundthesia-backend:before-workspace-20261116`.
- Reimported supported Ather service variables (names only logged): SMTP aliases, Google credentials, OpenRouter
  key and administrator email settings. Local database/encryption identities and callback addresses stay local.
  `/api/auth/options` reports both email and Google enabled. Live OAuth/provider research remains unverified.

The goal remains active. Second-workspace settings/directory acceptance is now covered; generic live runtime stays
setup-gated. Remaining coverage includes private-watch automation across owners, full replay/edit/reopen histories,
mid-run recovery, duplicate evidence candidates, native print/download acceptance and the broader responsive/admin
matrix. Earlier full-backend baseline failures are not represented as passing by these targeted results.

## Personal watch automation and rearming — 16 November 2026

- Previous goal turn classified as progress: deployed schema 0028 and browser-verified workspace settings fixes.
- Found shared service jobs correctly unable to read private rules, with no owner-scoped maintenance path. Added
  trusted hourly maintenance that enumerates workspace membership metadata, revalidates each member, then uses
  a fresh owner session for private rule text, matching and inbox writes. Shared job results contain counts only.
  Removed members and other workspaces are excluded. Only visible published/verified/caveated insights, within
  the watch creation/reopening and deadline boundaries, can match; retractions and unpublished candidates cannot.
- Consolidated the legacy signal watch hook onto canonical follow-up matching, including rule resolution and
  notification behavior. Private rule maintenance resolves before expiry so evidence received before a deadline
  can still resolve a rule even when the next hourly check occurs after that deadline.
- Reopening clears the displayed prior match and records `reopened_at`, preventing the same old insight from
  immediately confirming the watch again. Migration 0029 adds this nullable timestamp without rewriting history.
- Failed due-date updates now restore the saved date. A per-row in-flight guard disables competing status/date
  writes. Browser testing caught an additional date input-event issue: the date looked changed but had not been
  saved. Added onInput handling and verified `2026-11-20` in the database and after a real page reload.
- Invalid dates now return actionable HTTP 422 instead of a server exception. Watch load errors offer Retry
  loading watches. Empty evidence lists no longer render a misleading `[]` citation.
- Isolated browser acceptance: e2e-analyst created private rule `fu_309e38bed4ce4d6c` with keyword
  `audit-watch-acquisition`; synthetic published insight `audit_watch_automation_hit` resolved it. Owner inbox
  displayed Watch confirmed and its link opened the qualified resolved-watch view. Browser reopened the rule,
  saw no prior resolved-by link, saved a due date and reloaded. Re-running maintenance returned resolved=0,
  expired=0, leaving the reopened rule open for later evidence. Test state remains only in frontier_e2e.
  Evidence: `automatic-private-watch-preview.jpg` and `reopened-private-watch-preview.jpg`.
- Backend tests cover two owners, a separate workspace, duplicate maintenance, private notifications, removed
  members, deadlines, unpublished evidence, reopening, new evidence after reopening and malformed dates. The
  old manual-rule test fixture now runs matching in its actual owner's session instead of an anonymous session.
  Final targeted batch: 30 passed (45.00s), including UI workflows, workspace execution and private task outputs.
- UI final: 80 tests across 19 files pass; TypeScript/Vite production build, targeted Ruff and git diff --check
  pass. An earlier broader probe reported the existing replay fixture missing workflow parent records; that
  unrelated failure remains open and is not counted as a passing check.
- Migration rehearsal on frontier_privacy_rehearsal_20261116 reached 0029. Original-column checksum/count for
  all 24 follow-ups matched normal exactly; the new column was null for existing rows. Staged API health/watch/
  thesis/configuration probes returned 200. Snapshot queue inspection confirmed interactive routing.
- Normal preview deployed schema 0029, matched backend/UI, and `WATCH_MAINTENANCE_QUEUE=interactive` so hourly
  maintenance is consumed by its active worker. Other periodic queues remain separate. Final normal API probes
  returned 200; seven relevant source/image hashes match; worker consumes interactive,pipelines. Browser loaded
  normal thesis and Watch successfully. Research counts remain 74 insights, 2 conversations, 6 chat messages,
  86 evidence records and 246 configuration objects. No synthetic research was created in normal.
- Backup `data/backups/20261116T125230Z/` includes frozen frontier-final.dump and ui-before-watch.tar.gz. Previous
  schema-0028 image is retained as fundthesia-backend:before-watch-20261116, for use with a matching DB restore.

Goal remains active: continue full edit/reopen/replay histories, mid-run checkpoint recovery, duplicate evidence
candidates, baseline replay/footnote failures, remaining responsive/admin flows and generic-runtime acceptance.
Live provider authentication/research and native print/download acceptance remain unverified.

## Replay write controls, evidence timing and route state — 16 November 2026

- Previous goal turn classified as progress: deployed private-watch maintenance/rearming and verified its browser
  workflow. This continuation examined historical insight views and the existing replay regression failure.
- Reproduced enabled Useful, Watch and Deep dive controls while the browser displayed the replay banner. These
  actions, debate crux writes, private draft creation/editing and feed keyboard write shortcuts now respect replay.
  The API client also rejects intel mutation calls before fetch in replay, covering already-open/stale forms.
  Authentication and non-research requests remain usable. Returning live restores research actions.
- Pending deep-dive approval is discarded on entering replay, including a late approval response arriving after
  the mode switch. Ordinary HTTP 409 conflicts no longer become empty deep-dive approval dialogs.
- Insight detail state is keyed by insight ID. Navigating to another insight now clears the former insight's
  retraction form and local action state. Retraction forms are hidden if current permissions/replay disallow them.
- Evidence drawer already withheld undated evidence during replay, but the Sources list did not. Detail now
  withholds both undated insights and undated/future evidence under explicit replay. Unavailable evidence refs
  are removed from historical citation buttons and accompanied by an explanatory message. Live reads retain
  undated evidence for compatibility; no historical availability is invented.
- Fixed the replay regression fixture by adding its real shared workflow parent records. The privacy guard
  correctly rejected orphan timeline writes; production authorization was not weakened. The regression now passes.
- Browser on isolated audit_replay_original: live showed three synthetic timing sources; replay at local
  2 November 00:00 showed one, withheld future/undated contents and links, hid the later revision and disabled
  Useful/Watch/Deep dive. The known citation opened its stored quote. Back to live restored all three sources,
  the latest correction link and actions. Evidence: replay-readonly-evidence-preview.jpg.
- Concurrent story-isolation work introduced a temporary multiple-head migration conflict, reconciled into
  0030_story_workflow after 0029_watch_rearm. Restarted the isolated API after the chain was coherent and verified
  the combined source. A later final comparison found a privacy change suppressing unregistered-name outbox
  events for private analysis; the running normal release was restored while a fresh snapshot was built/tested.
- Final regression suite: 62 backend tests pass (67.22s), covering replay/UI/API/evidence, personal watches, private
  tasks, workspace execution/storage and workflow engine. Final snapshot check after the outbox privacy update:
  11 passed (13.56s). UI: 86 tests across 20 files pass; TypeScript/Vite production build, targeted Ruff and
  git diff --check pass. These targeted checks do not claim all full-backend baseline failures are resolved.
- Rehearsed schema 0030 against restored clone frontier_privacy_rehearsal_20261116. Original-column checksums
  matched normal for stories, insights, follow_ups, evidence and config_objects. No existing story needed private
  backfill in this dataset. Checks: data/backups/20261116T130540Z/replay-rehearsal-checks.json.
- Deployed matched image/build to normal preview. Schema is now 0030_story_workflow; ten relevant source/image
  hashes match (deployed-replay-hashes.json in the same backup folder). Five final normal API probes return 200;
  worker consumes interactive,pipelines. Browser verified replay-disabled actions and live recovery on smp_ins_02,
  then returned to T1 with 4w=4/1 and 12w=5/2. Normal counts remain 74 insights, 2 conversations, 6 chat messages,
  86 evidence rows, 246 config objects. No synthetic normal research was created.
- Backup data/backups/20261116T130540Z includes frontier-final.dump, its verified contents listing and
  ui-before-replay.tar.gz. Previous schema-0029 image is fundthesia-backend:before-replay-20261116, to be used
  with a matching database restore. Temporary preflight API 8003 was removed; the clone remains for audit.
  Normal browser evidence: replay-upgraded-normal-preview.jpg.

Goal remains active. Full historical edit/reopen state remains incomplete for mutable legacy records without
versions. Continue mid-run checkpoint recovery, duplicate evidence choices, baseline footnote behavior, remaining
responsive/admin flows and full generic-runtime acceptance. Native print/download and live-provider research
remain unverified; do not retry previously rejected browser download/print actions through alternate mechanisms.

## Inbox pagination, broadcasts and linked watches — 16 November 2026

- Previous goal turn classified as progress: deployed replay write controls and historical evidence boundaries.
- Browser reproduced an empty-page failure: archiving the sole notification at offset 50 left “No notifications”
  beside a total of 50, even though the previous page contained records. Inbox now clamps invalid/outdated page
  offsets to the last valid page after receipt changes. Status and offset are URL state, preserving filter
  selection on reload and browser navigation while retaining unrelated query parameters.
- Per-notification guards prevent competing read/archive requests until both mutation and feed refresh complete.
  Older refresh responses cannot overwrite a newer successful update. Refresh failures distinguish a saved
  receipt from a failed write and offer Retry loading inbox. Failed initial loads also offer that retry.
- Found HTTP notification visibility omitted all-workspace broadcasts and workspace administrator notices. API
  feed, unread count and receipt visibility now use the same audience expansion, derived from current workspace
  role. Legacy null-audience broadcasts match their documented all-members semantics. Another workspace, another
  person's private notice and administrator notices for a workspace viewer remain hidden. Global admin account
  role does not grant administrator notices in a workspace where that account is a viewer.
- Receipt updates use an atomic workspace/user-scoped upsert, preserving independent read/pinned changes from two
  concurrent tabs. Equal-timestamp notifications now have a deterministic ID tie-break for stable page boundaries.
- An older resolved-watch alert previously led to a resolved-only list after the watch had been reopened. New
  alerts include a focused watch ID, and the inbox upgrades legacy watch links from their stored source_ref. The
  focused API query retains normal owner/workspace filtering; the UI shows the current watch and a Show all
  watches action. Unknown/inaccessible focused watches show an appropriate empty state without leaking content.
- Isolated browser acceptance: added 36 labelled synthetic private notifications to frontier_e2e for a 51-item
  inbox. Archived the last page's sole item, reproduced the failure, restored it, then repeated the same archive
  after the fix. Browser automatically returned to page one with 50 notifications; no false empty message.
  Archived filter survived a real reload; Restore worked. Mark read changed badge 50 -> 49; Mark unread restored
  50. A synthetic workspace-wide broadcast became visible. An older Watch confirmed alert opened the reopened
  private rule fu_309e38bed4ce4d6c with current Open status; Show all watches restored the complete list.
  Test fixtures remain in frontier_e2e only. Screenshots: inbox-workflow-preview.jpg and
  linked-reopened-watch-preview.jpg. No normal notification receipts were changed in browser acceptance.
- Final backend suite: 36 passed (37.50s), including HTTP inbox visibility/receipts, concurrent updates, existing
  platform notification contracts, personal watches, workspace private state/execution, private outputs and intel
  API. UI: 93 tests across 20 files pass; TypeScript/Vite build, targeted Ruff and git diff --check pass.
- Rehearsed concurrent migration 0031_job_payload_privacy on the restored clone. Original payload/result fields
  and row counts remained identical for seven dead_letters and zero job_idempotency rows. Added ownership metadata
  quarantines unattributed legacy payloads rather than exposing them as shared material. These records remain
  stored; legacy attribution/review is still separate outstanding work. Checks are in
  data/backups/20261116T132541Z/inbox-rehearsal-checks.json. Six staged API probes returned 200.
- Normal preview deployed schema 0031 with the matched image/build. Twelve relevant source/image hashes match
  (deployed-inbox-hashes.json in the backup folder). Five final normal API probes returned 200; worker consumes
  interactive,pipelines. Browser loaded the normal inbox, selected Unread, reloaded and retained the filter, then
  returned to Inbox. T1 remains 4w=4/1 and 12w=5/2. Research counts remain insights 74, conversations 2, chat
  messages 6, evidence 86, configuration objects 246. Screenshot: inbox-upgraded-normal-preview.jpg.
- Backup data/backups/20261116T132541Z contains frozen frontier-final.dump, verified contents listing and
  ui-before-inbox.tar.gz. Previous schema-0030 image is fundthesia-backend:before-inbox-20261116, for use only with
  a matching restored DB. Temporary preflight API 8003 was removed. The rehearsal DB remains available.

Goal remains active. Continue complete historical edit/reopen state, checkpoint interruption/recovery, duplicate
evidence choices, baseline footnote behavior, remaining responsive/admin flows, legacy payload attribution/review
and full generic-runtime acceptance. Prior print/download restrictions and live-provider verification gaps remain.

## Workspace search keyboard, failures and context — 16 November 2026

- Previous goal turn classified as progress: deployed inbox pagination, broadcast and alert-link fixes. This turn
  audited workspace search with actual company/insight results and controlled test-service failure.
- Browser reproduced a keyboard destination bug: Enter on the Wisconsin data-centre insight result navigated
  to the first result, the Microsoft AI profile. Enter/arrow handling is now limited to the search field; focused
  links use their own native activation. Link focus updates the active option and chat identifiers are URL encoded.
- Search now exposes a labelled combobox/listbox relationship and active descendant, a Searching status and
  keyboard scrolling. At 390×844 the results list overflowed (513px content in a 422px viewport). Added scroll
  padding and verified the final selected row fully visible with scrollTop=91. The viewport was reset afterwards.
- Replaced fail-together searching with separately settled research/chat requests. A failing service no longer
  discards successful results or appears as “No matches”. Search failures have an explicit Retry search action;
  retries return focus to the input. Genuine successful empty searches still show No matches.
- Query responses are keyed to query/replay/account/workspace context. Old responses are ignored and old results
  are hidden immediately when context changes. The open search refetches when replay or identity changes.
  Sign-in error text now directs users to sign in rather than an API-token-only menu instruction.
- Browser verified the original keyboard case now opens /w/frontier/intel/insight/smp_ins_21, rather than the lab.
  Stopped only frontier-intel-e2e-api after checking no active jobs/chat turns. With a search dialog already open,
  the browser showed explicit research/chat 502 failures and Retry, without No matches. Restarted that same API;
  health returned 200. Retrying the unchanged query restored all seven results and removed the error.
  An earlier outage attempt coincided with app initialization and correctly reached Workspace unavailable; its
  existing Retry recovered after API restart. No normal service was stopped for this test.
- Unit tests additionally cover successful partial results, genuine empty results, late query responses, replay/
  account refresh, encoded chat links and input/list keyboard behavior. Updated the mobile-drawer search focus
  assertion for its new combobox role. Final UI suite: 101 passed across 22 files; TypeScript/Vite build and
  git diff --check pass. The count includes concurrent repository UI tests; no backend change was needed here.
- Deployed only the tested UI bundle to normal 4173. Its backend image/start time are unchanged and schema stays
  0031_job_payload_privacy. Normal browser verified all seven Microsoft results and the correct keyboard-selected
  insight destination, then left search open as a usable deliverable. Normal/test API health are 200. Research
  counts remain insights 74, conversations 2, chat_messages 6, evidence 86, config_objects 246.
- UI rollback archive and source/build/backend verification manifest are in
  data/backups/ui-search-20261116T134441Z/. Installed index checksum and relevant source checksums match the
  verified build; backend image and start time checks both confirm it was not restarted. The latest full database
  backup remains data/backups/20261116T132541Z/. Evidence: search-outage-preview.jpg, search-recovery-preview.jpg,
  search-mobile-preview.jpg and search-upgraded-normal-preview.jpg. No research data was created or changed.

Goal remains active: continue historical edit/reopen state, checkpoint interruption/recovery, duplicate evidence
choices, baseline footnotes, the remaining responsive/admin matrix, legacy payload attribution and generic-runtime
acceptance. Prior native print/download restrictions and live-provider verification gaps remain in force.

## Task detail recovery and complete history paging — 16 November 2026

- Previous goal turn classified as progress: deployed search keyboard/failure/context fixes. This turn audited
  task cancellation, transient read failures and history beyond the latest 50 rows.
- Task details previously stopped polling after a failed GET; the page Refresh refreshed only the list. The
  resource hook now exposes HTTP error status. Active task/run polling survives transient failures while stopping
  on missing/unauthorized/invalid requests. Initial/detail errors expose retry controls; Task page Refresh also
  reloads the selected detail. Successful terminal states stop polling. No old private detail is displayed on error.
- Added Cancel this task in the detail itself, using the same in-flight guard as the list. It works when the
  selected task is outside page one. Cancellation-requested tasks explain that the worker has not stopped yet.
  Run cancellation races now report Run already finished when the API returns cancelled=false. An accepted
  resume immediately reflects queued state while refreshing, preventing another resume click against stale data.
- Task output no longer treats an arbitrary tool-result id as a workflow run id. Explicit workflow_run_id is
  authoritative; result.id fallback applies to workflow tasks only. Run links are URL encoded.
- Task/run list APIs now accept validated offsets and bounded page sizes, with stable timestamp/ID ordering.
  Existing default list responses remain compatible. The UI requests one extra row to determine Next availability
  and renders 50 rows per page. Empty outdated pages return to the first page. Task thread filters are preserved.
- Preset choices now come from all visible workflow history, not just the first 50 rows. Exact preset filtering
  happens on the server. Preset and page live in the URL; changing preset resets the page. Run detail return links
  retain the originating list context. Metadata failure keeps run rows usable and offers a preset-choice retry.
  Queued runs now trigger polling in the history list as well as running ones.
- Isolated fixtures: 50 terminal task rows plus older queued bg_audit_history_old; 55 labelled workflow-history
  rows including frontier/audit_older@0 only in old history. These were metadata fixtures, without executing jobs.
  An owner-only test alert opened the older task. Browser verified it had a detail Cancel control while absent
  from page one. Stopped only frontier-intel-e2e-api; the task showed a transient 502. Restarted that same API,
  and polling recovered the detail without a manual reload. Cancel then changed queued -> cancelled with an end
  timestamp. Browser paged to the older task, opened it and closed back to offset=50.
- Browser also selected the older-only preset, opened its run, returned and reloaded with the filter retained.
  In full history, opened audit_history_run_15 on page two and returned to the same page. No test run/task
  fixture was created in normal. Screenshots: older-task-cancelled-preview.jpg, run-history-filter-preview.jpg,
  run-history-page-preview.jpg. This proves UI/read recovery and queued cancellation; actual worker interruption
  and resumption from a persisted mid-run checkpoint remain separate outstanding acceptance.
- Tests: 111 UI tests across 23 files pass; production build and targeted Ruff/diff checks pass. Six focused
  history API checks passed; the final combined execution/ownership/notification/watch/workflow suite passed
  51 tests (65.13s). These include private run/preset exclusion, owner-scoped task pages, bad bounds, polling
  recovery/stop behavior, independent detail cancellation, older-page navigation and cancellation race messaging.
  One earlier full UI attempt hit the pre-existing timing-sensitive watch-date assertion; its isolated rerun
  and subsequent complete 110/111-test runs passed. No watch implementation change was made to mask it.
- Staged full backend against frontier_privacy_rehearsal_20261116 on unchanged schema 0031. Six staged API probes
  returned 200; invalid limit/offset probes returned 422. Nine relevant source modules matched the staged image
  before deployment. Normal release uses the same staged image and tested frontend index. A final comparison
  found newer concurrent authority edits in services/background/runner.py and db/workspace.py after that snapshot.
  They, and the related authority implementation, remain local work pending separate validation/deployment.
  Exact evidence: data/backups/20261116T141248Z/deployed-history-checks.json. Do not claim the evolving source tree
  as a whole was verified by this release's tests.
- Normal browser now reaches eight additional saved workflow runs beyond page one. Opened smp_run_45, read its
  two completed steps, and returned to page two. Screenshot: history-upgraded-normal-preview.jpg. Normal health
  and task/run/preset/thesis probes returned 200. Schema stays 0031; saved counts remain insights 74, conversations
  2, chat_messages 6, evidence 86, config_objects 246. No normal run/task mutations were performed.
- Backup data/backups/20261116T141248Z includes frozen frontier-final.dump, verified contents listing and
  ui-before-history.tar.gz. Previous backend image: fundthesia-backend:before-history-20261116. Both releases use
  schema 0031; roll back the matching UI/backend pair together. Temporary API 8003 was removed. Isolated API was
  restored and healthy after deliberate outage testing.

Goal remains active. Prioritize validation of the concurrent authority changes before their deployment, then
continue persisted mid-run recovery, full historical edit/reopen state, duplicate evidence choices, baseline
footnotes, remaining responsive/admin flows, legacy payload attribution and generic-runtime acceptance. Native
print/download restrictions and live-provider verification gaps remain unchanged.


## HTTP execution authority verification — 16 November

Reproduced a request race in which a member promoted after route authorization acquired the broader role and
pack scope in a directly queued resume envelope. HTTP domain requests now bind a membership-authority snapshot
in the ASGI context before dispatch; later membership resolution can narrow, but cannot expand that authority.
Nested services also bound an explicitly supplied principal and tool context to that snapshot. The tool context
is copied so the caller is not mutated. Setup, directory, archive/restore and catalog paths are matched from their
registered routes, including trailing-slash redirects; signed ingestion retains its independent authentication.

The failing HTTP regression changed from captured admin/pack:* to the original operator/pack:research. A second
regression reproduced and fixed expansion through an explicitly supplied nested principal. Final validation:
**85 passed** in the combined execution/port/workspace/UI/agent-security suite; **19 passed** in the final focused
execution/ingress/catalog suite, including the tool-context assertion. These suites overlap; counts are not added.
Ruff and changed-file whitespace checks pass. Output: `WORKSPACE_HTTP_AUTHORITY_TESTS.txt`.

Rechecked Ather environment integration without displaying values. Supported source settings and SMTP aliases
match the ignored mode-0600 target `.env`; the running normal API and worker each match all ten populated
configuration settings checked. Browser verified email and Google choices and collapsed advanced token fallback;
evidence: `ather-env-signin-verified.jpg`. Live provider calls remain cache-only, and real Google account login
still requires the callback registration described in `ATHER_PORT_STATUS.md`.

These authority fixes are **source-verified, pending release**. Normal preview remains on the previously tested
history image and schema 0031. Newer private-billing/delivery migrations 0032/0033 and concurrent implementation
need their own migration rehearsal and coherent release checks before promotion. No normal-data migration or
backend replacement was performed for this verification. Broad UI acceptance and persisted mid-run recovery
remain open.


## Authority, delivery and persisted crash recovery release — 16 November

The normal API and worker now run the immutable `fundthesia-backend:ui-authority-audit-20261116` snapshot,
also tagged `fundthesia-backend:ui-preview`, with the tested frontend from
`/tmp/fundthesia-authority-release-20261116/ui/dist`. Both databases used for browser testing are at
`0033_delivery_bindings`; the isolated API/worker now use the immutable image, without the old `/source` bind.
Do not assume editing source immediately updates those running processes.

New browser findings fixed:

- Clearing workspace delivery destinations used to encrypt empty values and keep reporting all four fields as
  configured. Saving an explicit empty value now removes that destination. The isolated admin browser saved a
  clear on an audience with no real destinations, then checked status: no destinations configured. No outbound
  message was sent. Regression checks cover the write-only response, reload, persisted empty configuration and
  absence of inherited deployment destinations. Screenshot: `delivery-cleared-preview.jpg`.
- A separate producer CLI exited abruptly from the second deterministic workflow step. Under the asynchronous
  checkpoint default, resume repeated its completed predecessor and lost the predecessor's original output.
  Workflow invocation now uses synchronous checkpoint durability before advancing to the next superstep.
  A subprocess/Postgres regression reproduces the abrupt exit without draining the checkpointer on teardown.
  Recovery also marks abandoned running step attempts interrupted, with an end time, before starting a new
  attempt. Existing attempt history remains visible.
- Browser acceptance for `audit_persisted_crash_v3_20261116`: started the two deterministic steps in a separate
  CLI process, exited that process with code 73 during step two, then used Cancel -> Resume in the UI. A fresh
  worker recovered the persisted PostgreSQL checkpoint. Browser displayed succeeded, 2/2 steps, cost $0.0000,
  and the previous interrupted attempt. Database checks prove one successful first-step row, one interrupted
  second-step row, one successful second-step row, and the exact original first-step marker in final output.
  Screenshot: `persisted-checkpoint-recovery-preview.jpg`. The earlier zero-budget probe failed before executing
  a step; the v2 probe preserved evidence of the original repetition bug. All these fixtures remain isolated in
  frontier_e2e. No model/provider calls or normal run mutations were made for this acceptance.
- Reviewer browser sign-in could not read the admin-owned recovery run (not found); workspace settings disabled
  editing, omitted Save configuration draft and omitted delivery-management controls. This supplements the
  request/nested-principal authority regressions from the previous entry.

Validation and release:

- Final immutable-source suite: **86 backend tests passed** (execution, delivery, private billing/files/state/tasks,
  ingress, run/UI APIs, workspaces/catalog, Ather port and workflow engine). Frontend: **113 tests across 24 files**
  passed; production build passed. Final Ruff checks passed. Evidence: `WORKSPACE_AUTHORITY_RELEASE_TESTS.txt` and
  `WORKSPACE_AUTHORITY_RELEASE_UI_TESTS.txt`. Earlier overlapping focused runs are not added to these counts.
- Backed up normal to `data/backups/20261116T143621Z`, including a frozen `frontier-final.dump` with verified
  contents, checksums, file/evaluation backup, old UI tar and staged manifest. Also backed up frontier_e2e before
  migration. Previous normal image: `fundthesia-backend:before-authority-20261116` (schema 0031).
- Rehearsed 0031 -> 0032 -> 0033 on `frontier_authority_rehearsal_20261116`. Compared original-column row counts
  and content hashes across 118 application tables: unchanged except active worker heartbeat metadata. No old
  delivery intents existed in this normal copy. The billing migration preserves old bytes while withholding
  unattributed private receipts; it does not infer personal ownership from ambiguous run naming.
- Final preflight returned 200 for health, workspaces, tasks, runs, presets and theses; analyst delivery management
  returned 403 and invalid task limits 422. All 595 staged backend files matched the final preflight image.
  Deployment verification confirms normal and isolated API/worker image IDs match the tested candidate, and the
  normal frontend index matches the tested build. Backup manifests record exact checks.
- Normal counts remain insights 74, conversations 2, chat_messages 6, evidence 86, config_objects 246. The normal
  browser opened smp_run_45 with its two completed steps and returned to offset=50, preserving the eight older
  saved runs. Screenshot: `authority-upgraded-normal-preview.jpg`. Final normal API read probes and health pass.
- New concurrent source changes continued after the immutable snapshot: the final deployment manifest records
  20 differing existing files, including gateway/replay, publication/evidence and entity/settings work. They are
  excluded from this tested release and need separate acceptance. Do not equate the evolving checkout with the
  image or overwrite those changes with the staged snapshot.

Rollback must retain ownership boundaries: the previous image/UI belong to schema 0031. Keep the new database
intact; restore the frozen backup into a separate database and use its matching old image/UI if rollback becomes
necessary. Do not force the privacy-protected migrations backward or start stopped pre-authority containers
against a newer database as a substitute for a matched rollback.

Goal remains active. Persisted checkpoint recovery is now verified for the explicit orphan Cancel -> Resume
path; automatic dead-worker detection and simultaneous cancel/resume/old-worker races still need acceptance.
Continue with the newer source integration, full historical edit/reopen state, duplicate evidence selection,
baseline footnotes, remaining responsive/admin workflows, legacy attribution review and setup-gated generic
runtime. Real provider/Google verification and native print/download limitations remain as previously recorded.
Temporary preflight API 8003/UI 5175 were stopped and removed; normal 4173/8001 and isolated 5174/8002 remain up.


## Watch history and repeated-resolution acceptance — 16 November

Browser reproduced the missing-history bug on the existing isolated 5174/8002 release: manually confirmed
fu_309e38bed4ce4d6c, then reopened it. Replaying 2026-11-16T14:56:11Z displayed open even though the watch was
confirmed at that time. Existing closed_at-based inference loses previous cycles and also returns current
text/deadline values after later edits. Two regressions failed before implementation: reopened-state replay and
original text/deadline replay.

Implemented full recorded-state projection:

- Migration 0035_watch_history adds an internal history field to follow_ups. A PostgreSQL trigger captures actual
  insert/update time and the row state, including bulk scheduler updates, in the same transaction as the change.
  Updates cannot replace old history. A migration-time baseline establishes what is known then; it does not
  fabricate old state from a backdated created_at. Downgrade refuses to discard recorded changes.
- Watch, overview rail, insight followups, book counts/cruxes and note evidence packs use the recorded state before
  filtering, sorting or limiting. Unknown historical state is withheld. Watch's opt-in with_history response keeps
  the original list contract for older callers; the UI requests and displays the unknown-state count. The other
  affected page payloads carry the same availability metadata. New explanatory notices distinguish unrecorded
  historical conditions from evidence that no conditions existed. Snapshots retain their current row's workspace,
  personal-owner and insight-parent access boundary.
- Fixed repeated-resolution notifications: each closure has a distinct deduplication key. Re-saving the same
  status does not change the closure time, and editing the deadline of a resolved watch creates no new alert.
  Resolving after a reopen does create a fresh owner-only alert.
- Replay Apply no longer silently truncates seconds/milliseconds from a shared cutoff. The native input allows
  that precision and retains the original instant. The focused round-trip test uses a millisecond cutoff.

Verification uses a separate database and immutable candidate, not the normal research database:

- Candidate: /tmp/fundthesia-watch-history-release-20261116, image fundthesia-backend:ui-watch-history-20261116.
  API container fundthesia-watch-history-api listens on 8004. UI on http://watch.localhost:5176 uses a separate
  hostname so test session cookies cannot replace the normal or original isolated environment's cookies.
  UI preview process handle 92537 remains live for continued acceptance; browser tab 12 is marked for handoff.
- Database frontier_watch_history_e2e_20261116 is a restored copy of frontier_e2e, backed up under
  data/backups/watch-history-20261116/e2e-before-history.dump. Rehearsed 0033 -> concurrent 0034_private_measurements
  -> 0035_watch_history successfully. Every existing followup has an initial snapshot (29/29). After browser
  edits, downgrade to 0034 failed with Cannot discard recorded watch changes; schema remained 0035.
- Browser first verified the explicit unavailable-history notice for the older 14:56:11Z cutoff. Then confirmed
  the tracked watch at 15:10:12.732694Z, reopened it and saved later deadlines. Replay at 15:10:12.733Z displays
  confirmed and the original 20 November deadline, with controls disabled. Live retained open and the later
  23 November deadline. After re-resolution and a further deadline edit, live is confirmed and due 24 November.
  The older replay still shows confirmed/due 20 November. Screenshot: replayed-watch-history-preview.jpg.
- Inbox verification shows separate fresh Watch confirmed entries for the two new closures. Following the
  latest alert opens the focused watch with status=all. The watch had two notifications after the first new
  closure, three after re-resolution, and still three after the later deadline edit. No external delivery or
  model/provider call occurred. This test changed only the copied database after staging; the earlier original
  isolated reproduction left its test watch open.
- Staged suite: 26 backend checks passed, covering replay cycles, original mutable fields, shared rail/insight
  history, bulk expiration, legacy unavailability, owner isolation, repeated alerts and notification/privacy/UI
  regressions. Frontend: 116 tests across 25 files passed; production build passed. A final focused run after the
  TypeScript-only test selector correction passed all six watch/precision tests. Ruff and whitespace checks pass.
  Reports: WATCH_HISTORY_BACKEND_TESTS.txt and WATCH_HISTORY_UI_TESTS.txt.
- Extended source suite: 41 passed, one failed. test_number_badges_quoted_and_computed also fails when run alone
  against the prior immutable authority release, without watch-history changes. Its failure is preserved in
  WATCH_HISTORY_EXTENDED_TESTS.txt and WATCH_HISTORY_BADGE_BASELINE.txt; it is not suppressed or counted as a
  passing check. The old replay fixture was updated to assert explicit unavailability because its only watch
  state was inserted after the historical cutoff; new tests separately prove exact recorded historical states.
- Candidate API files match the staged backend manifest exactly. The staging report records 13 newer existing
  source files changed afterward; they are excluded from candidate acceptance. More newly added source files
  may also exist and require their own integration review.

Release remains pending. Normal backend/worker still run the authority image at schema 0033, with unchanged
counts: insights 74, conversations 2, chat_messages 6, evidence 86, config_objects 246. Normal ui/dist has been
rebuilt by concurrent work repeatedly during this acceptance and no longer matches either immutable tested UI.
Do not claim normal frontend parity from these isolated results. A briefly local source UI build was retained
separately and the authority UI restored early in this turn; later concurrent builds replaced it again. Next
release work should serve stable release assets, validate the newer measurement migration and integration,
then promote a coherent tested backend/UI pair. No normal migration to 0034/0035 was performed here.

Goal remains active. Complete cross-page browser acceptance of recorded watch state, normal release/integration,
remaining insight edit/reopen/retraction history, duplicate evidence choices, number badges/baseline footnotes,
responsive/admin workflows, generic runtime readiness and worker recovery races. The existing provider and
native print/download verification limits still apply.


## Watch-history rollout and stable preview acceptance — 16 November

Promoted the immutable watch-history candidate after normal-data migration rehearsal and cross-page browser
acceptance. Normal API/worker and original isolated API/worker now run
`fundthesia-backend:ui-watch-history-20261116` (also `ui-preview`) at schema **0035_watch_history**. The copied
history API 8004 uses the same final image. All 604 staged backend files match the running normal API.
Newer concurrent source changes remain excluded; the final deployment manifest lists 36 differing existing
source files. Do not treat that list as an inventory of all newly added unreviewed files.

Stable preview behavior is fixed:

- Vite accepts PREVIEW_DIST and identifies pinned-asset previews with an HTTP header. Normal 4173 now serves
  data/preview-ui/current, atomically selected to data/preview-ui/watch-history-20261116. The previous pinned
  authority assets remain available. Development builds into ui/dist no longer replace a running release.
- scripts/start-preview.sh reuses selected assets, normalizes relative asset paths, checks the selected backend
  image marker before container startup, and verifies the running UI actually matches the selected index.
  A fresh installation without assets builds its first UI once. Generated release assets are Git-ignored.
- Verified shell syntax, normal startup/reuse, relative-path startup, rejection of a different UI selection, and
  rejection of a mismatched backend marker. HTTP verification proves the served index matches the staged build
  while differing from the concurrently rebuilt ui/dist. No source-build overwrite or competing preview was
  needed to prove this. Normal frontend server handle is now 63605; the older 4173 runner was stopped.

Final notification edge case fixed before promotion: editing a legacy resolved watch could reissue its older
alert under the new closure-qualified key. The API now calls the resolution notifier only when status actually
changes. A legacy-key fixture in the copied history DB retained one notification after saving a 1 December
2026 deadline in the browser. Regression suite passed 25 checks; screenshot legacy-watch-deadline-preview.jpg.

Additional cross-page browser acceptance used only the copied history database:

- Added synthetic shared crux audit_shared_watch_history linked to smp_ins_24 / AMZN, originally open and due
  17 November. Recorded cutoff 2026-11-16T15:31:20.358Z, then confirmed it and changed its deadline to 1 December.
- Historical insight Follow-ups showed the original open state and 17 November deadline. Historical AMZN detail
  listed it under Open cruxes. Overview Watching placed it first with that earlier deadline, proving projection
  happens before sorting/limiting. Book's AMZN open followup count was two in replay and one after Back to live.
  No synthetic shared fixture was created in normal or original frontier_e2e for this acceptance.

Release validation and preservation:

- Expanded staged backend suite: 81 passed, including measurement isolation, private billing/files, execution,
  delivery, tasks, watch history, notification, replay, workspace and catalog checks. Publication/port/generic
  runtime suite: 23 passed. Final legacy-alert/watch/notification/replay regression run: 25 passed. These groups
  overlap; their counts are not added. Frontend's 116 tests across 25 files passed; the final preview-config
  build passed. Existing focused precision/watch run passed six tests. Shell and changed-file whitespace checks
  pass. Reports: WATCH_HISTORY_RELEASE_TESTS.txt, WATCH_HISTORY_PUBLICATION_TESTS.txt,
  WATCH_HISTORY_LEGACY_ALERT_TESTS.txt, and the preceding UI reports.
- Restored the normal backup to frontier_history_release_20261116 and rehearsed 0033 -> 0034 -> 0035 before
  promotion. Original-column row counts and hashes matched across all 118 application tables apart from live
  worker heartbeat metadata. All existing numerical panels retain shared scope: features 783, lab_kpis 783,
  compute contracts 32, benchmarks 18 and experiment cards 6. Original bytes were not removed.
- Normal/preflight API comparisons matched the 10 portfolio positions, lab KPI data, contracts (25 visible
  contract rows) and T1 scores (4w up4/down1, 12w up5/down2). Browser preflight rendered the portfolio and T1;
  normal browser rendered those same thesis scores after deployment. Final health, book, lab, watch and run
  preset probes pass. Normal live watch response has 19 open rows and zero unknown-history rows.
- Normal replay of 15 November now clearly states that historical state is unavailable for 22 older watch
  conditions, withholding today's values. Back to live restores existing records. Screenshots:
  watch-history-upgraded-normal-preview.jpg and watch-history-live-normal-preview.jpg. This is an explicit
  knowledge boundary, not reconstruction of missing old snapshots.
- Normal counts remain insights 74, conversations 2, chat_messages 6, evidence 86, config_objects 246. No normal
  research/task/watch fixture or mutation was introduced during release checks. Model calls remain cache-only.

Backup data/backups/20261116T152045Z contains the frozen verified schema-0033 frontier-final.dump, file/evaluation
backup, old pinned UI tar, prior preview selection, dump checksums, original isolated DB dump, staged manifest,
migration comparison and deployed-watch-history-checks.json. Previous image:
fundthesia-backend:before-watch-history-20261116. Keep a newer DB intact if rollback is required: restore the
frozen backup into a separate database and pair it with that old image/UI. Do not force ownership/history
protected downgrades or relabel private measurements to recover a panel.

Temporary preflight API 8003/UI 5175 were removed after acceptance. Normal 4173/8001, original isolated 5174/8002
and copied history preview watch.localhost:5176/8004 remain available. The copied preview has no worker. Browser
normal tab 3 is a deliverable; tab 7 and history tab 12 remain for handoff.

Goal remains active. Cross-page recorded-watch replay and normal rollout are now verified. Next integrate newer
source changes into a fresh coherent candidate, address duplicate evidence selection and baseline number badges /
footnotes (the known badge-test failure reproduces on the previous release), complete remaining insight history,
responsive/admin, generic-runtime readiness and worker recovery/race acceptance. No claim of full workflow
coverage or overall completion is made.


## Evidence provenance and first-key readiness release — 16 November

Browser reproduced ambiguous evidence selection using two owner-private quotes with identical text and source
titles but different source URLs and evidence references. Both choices had the same checkbox name and visible
content. Fixtures were created only in frontier_watch_history_e2e_20261116: source items audit-identical-quote-a
and audit-identical-quote-b under audit-evidence-choices. Their text explicitly identifies the E2E audit.

Fixed the publication UI:

- Editable choices show source title, full source address and stable quote reference. Accessible checkbox names
  include source and reference, so identical text can be selected unambiguously. HTTP/HTTPS addresses are links
  outside the checkbox label; unsupported schemes remain non-actionable text. Links use noreferrer/noopener.
- The read-only submitted/reviewer view shows the same source address/reference for the selected evidence.
  Uncertain sharing metadata uses the neutral Supporting quote label; private sharing is labelled when known.
  Existing backend verification and explicit sharing approval remain authoritative.
- Desktop browser chose source B, verified source A stayed unchecked, saved the private draft, closed/reopened
  it, changed search to an unrelated query and retained B. Verification passed. After explicit sharing approval
  in the copied environment, submitted draft_da4326d6ddc048fd for review. The submitted view showed B's URL and
  reference, no A URL and zero editable source-choice checkboxes. Database evidence_ids contains only B:
  ev-0b8118815934562d82b2fb6454f4988d38d9b6a8fbe4a2eda88aac5b68fba335. No public insight or external message
  was created. Screenshot evidence-choice-review-preview.jpg.

The final UI run exposed an intermittent keyboard-navigation failure. Feed content can become visible while
useHotkeys is still waiting for its enablement passive effect, dropping the first o keypress. A deterministic
paint-boundary test failed before the fix. The hook now attaches its listener in a layout effect before paint.
The final full UI run passes 120 tests across 26 files, including readiness, modal suppression, typing/native
Enter behavior and feed return context. Normal browser o opened smp_ins_01 from the high/14-day/recent feed;
Today returned to the identical filter URL and retained the high selection.

The old number-badge baseline failure was an invalid expectation, not a reason to weaken numeric verification.
A bare 9 is a count and cannot establish 9 percentage points. Corrected the existing pipeline fixture to pass
{value:9, unit:PCT} and added an explicit assertion that an untyped 9 still leaves 9% unsupported. No production
number parser, tolerance or badge code changed. The complete pipeline_gaps file now passes all 17 checks,
including the quoted-source badge checks. This resolves that particular recorded baseline failure; other
baseline failures and footnote behavior still require acceptance. Report TYPED_BADGE_PIPELINE_TESTS.txt.

Release and preservation:

- UI-only candidate /tmp/fundthesia-evidence-choice-release-20261116 starts from the previously deployed immutable
  watch-history snapshot, applying only PublishInsight, hotkey readiness and their tests. Its backend differs
  only by the typed-badge test fixture; no backend runtime code or migration changed. Final UI tests: 120 passed;
  production build passed. Report EVIDENCE_CHOICE_UI_TESTS.txt. The earlier intermediate navigation failure is
  retained in the local test log; it was addressed by the new deterministic regression rather than a delay.
- Normal frontend now selects data/preview-ui/evidence-choice-20261116 through current, with the same tested
  schema-0035 backend image marker. Server handle 39323 on 4173 serves the exact tested index and passes startup
  reuse checks. Copied evidence UI 5176 now uses this same candidate, handle 21472, against copied API 8004.
  Normal and original isolated APIs/workers were not restarted for this UI-only release.
- Backup data/backups/evidence-choice-20261116 retains the previous pinned UI tar/selection, candidate diff,
  source manifest and deployed-evidence-choice-checks.json. UI rollback can reselect the previous watch-history
  assets with the same running backend/schema. No normal data migration or synthetic fixture was introduced.
- Normal browser opened a blank private draft, searched the existing planned funding round quote and displayed
  its source URL https://news.example/openai-round-cut and reference ev-7fd03468. Closed without saving, selecting
  or sharing any normal record. Screenshot evidence-choice-deployed-normal-preview.jpg. Normal counts remain
  insights 74, conversations 2, chat_messages 6, evidence 86, config_objects 246.
- The deployed index and image marker match the staged release. The final manifest records 57 differing existing
  source files from concurrent work outside this candidate; newly added unreviewed files may also exist.

Mobile acceptance is not claimed. The high-level viewport override did not change the actual 1280x720 browser
viewport. A raw CDP device-emulation request was rejected by automatic approval review because CDP permission was
declined. No alternate emulation route was attempted after rejection. Reset the high-level override and closed
its temporary tab. The earlier screenshot was renamed evidence-choice-desktop-source-preview.jpg because it was
actually desktop-sized. The browser has no remaining emulation change from this attempt.

Goal remains active. Duplicate quote provenance and desktop selection/review are now verified, and the specific
numeric fixture baseline is resolved. Continue newer-source integration, remaining duplicate-finding publication
choices, baseline footnotes, full insight-history workflows, responsive/admin acceptance, generic readiness and
worker recovery races. Mobile validation remains an explicit coverage gap under the browser restriction.
