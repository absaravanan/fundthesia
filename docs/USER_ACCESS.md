# Users and access

Open **Users & access** in the research sidebar, or **Admin → Users & access**.
Workspace settings also links to this screen. Writable workspace administrators can search members,
add an existing account by exact email or create one, edit roles/read-only status/audience grants,
and remove workspace membership. Other roles see an explanation of the required access and the role guide.
The screen works before research runtime activation.

Access is workspace-scoped. Account-wide read-only restrictions still apply. Removing a member
blocks subsequent workspace requests from existing sessions and API tokens, while retaining their
account and saved work. At least one writable administrator must remain. Member changes are audited.
No invitation is sent: accounts sign in using the installation's configured email or Google sign-in.

## Initial administrator

Apply database migrations, configure email or Google sign-in, and keep `DEMO_USERS_ENABLED=0`
(the default). In an empty installation, from `backend/` run:

```sh
.venv/bin/python -m services.auth.setup --email owner@example.com --name 'Workspace owner'
```

This provisions the first administrator in the Frontier workspace. The command refuses to run
when accounts already exist. Subsequent administrators are added through Users & access.

For a local demo only, set `DEMO_USERS_ENABLED=1` before bootstrapping. Seeding creates missing
admin/demo/reviewer accounts but never overwrites an existing account's role, read-only restrictions,
audience grants or workspace membership. Disabling demo seeding does not delete existing accounts
or revoke previously issued tokens; remove unwanted memberships explicitly.

## Main app deployment — 16 November 2026

This feature is deployed in the main app, including sidebar/settings links, pre-activation access, console authorization checks and the initial-admin command. All 150 UI and 32 focused backend checks pass for the release. Main data and memberships were preserved; no administrator was provisioned during deployment. See [deployment and rollback notes](MAIN_PREVIEW_DEPLOYMENT.md).
