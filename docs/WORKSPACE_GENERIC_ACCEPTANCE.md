# Generic workspace acceptance

16 November 2026. All browser records described here are synthetic, in the disposable `fundthesia_browser_acceptance` database on the isolated PostgreSQL test server. The application database and its durable volume were not modified by this acceptance run. The isolated API used cache-only model execution and a separate file directory. No external notification was sent.

## Independently configured use case

The workspace was named **Credit research acceptance**, with audience **Credit committee** (`credit`), feed title **Credit monitor**, and entity type **Issuer**. Its generic catalog contained the research assistant, research insight type and monitor workflow, rather than Frontier's catalog. No code branch was added for its workspace ID or name.

A synthetic fund disclosure stated: “Cedar Holdings repaid its senior credit facility in full.” The generic monitor verified and published this finding and generated a source-cited research report. Its current published insight was `ins_a9eea32577ec4f84`; the report was `report_bb706ffa890ad8ac6f84761e09970b3ce5766a91`.

## Observed browser behavior

1. An administrator signed into the isolated UI at port 5185. The overview displayed **Credit monitor · Credit committee**, the verified repayment finding and **Research update**. Navigation reflected the enabled generic views, with no implicit portfolio or lab module.
2. The entity editor showed the configured issuer fields. Saving `rating=BBB` and `secured=false` retained both typed values in the shared detail view.
3. The administrator created a private chat. Cache-only execution displayed an explicit abstention when no saved model response was available; it did not invent research or publish a finding.
4. After switching to a second member, the first member's exact chat URL returned “Not found”, and Recents contained no first-member conversation. The second member's inbox count also excluded the first member's private completion event.
5. The second member's overview displayed the **same canonical insight ID and report ID**, using the same shared labels and configuration. There was no per-member template or insight copy.

The browser check exposed domain-specific fallback starter prompts. Those fallbacks were replaced with generic research prompts; workspace-owned quick prompts remain configurable through the knowledge catalog. The watch placeholder and private-chat audience label were generalized as well.

## Automated evidence

- `test_workspace_generic_runtime.py`: independent catalog, custom agent/type, private chat execution, explicit selected publication, same-workspace sharing and foreign-workspace rejection.
- `test_workspace_monitor.py`: real intercepted RSS connector, fresh collection before frozen cutoff, verified candidates, private human reports, reviewed automation and configured automatic publication, report idempotency.
- `test_workspace_delivery.py`: encrypted write-only destinations, canonical shared-content rendering, intercepted transport, revoked actor/retracted revision cancellation, and no inherited environment destination in a new workspace.
- `test_workspace_audiences.py`: arbitrary audience IDs, configured presentation/filter/lanes, custom entity search, generic source updates and reference-preserving configuration changes.
- `test_workspace_portfolio.py`: separate fund selection and report provenance; technical profiles and theme maps resolve from each workspace's catalog and remain empty in other new workspaces.
- `test_workspace_measurements.py`: private calculations cannot overwrite shared panels or expose private provenance through direct IDs, expressions or derived measurements.

The full backend, UI, lint, build, fresh-install, schema-parity and saved-backup reports are linked from [WORKSPACE_IMPLEMENTATION_STATUS.md](WORKSPACE_IMPLEMENTATION_STATUS.md). Test transports and fixture model responses prove the application contracts; paid live providers were not exercised.
