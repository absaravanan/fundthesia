# openai/codex-security Codex Security GitHub Action 0.5.0

URL: https://github.com/openai/codex-security/releases/tag/action-v0.5.0

SHA-256: 022cc7f0ae39732840c0a87893fd0c707704dde384ed8ac7a7fd44ea37a8db3a

````text
GitHub Action for [Codex Security 0.5.0](https://github.com/openai/codex-security/releases/tag/npm-v0.5.0). Installs `@openai/codex-security@0.5.0`.

## Highlights

Changes since `action-v0.3.0`:

- The `provider` input now supports Amazon Bedrock (`amazon-bedrock`), OpenRouter (`openrouter`), and Fireworks (`fireworks`). OpenAI remains the default. Other providers require an explicit `model` and their own credentials. ([#1677](https://github.com/openai/codex-security/pull/1677))

- The Action supports GitHub Enterprise Cloud on `*.ghe.com`, including HTTPS and SSH checkouts. GitHub Enterprise Server remains unsupported. ([#1713](https://github.com/openai/codex-security/pull/1713))

- Artifact uploads now report archive and input-stream failures with the original error and cancel active streams. ([#1671](https://github.com/openai/codex-security/pull/1671))

## Use this release

Update the Action reference in your workflow:

```yaml
- uses: openai/codex-security@b46717e825c91fe01a350f496c3f6e4b6acfa457 # action-v0.5.0
```

For a new workflow, follow the [setup guide and examples](https://github.com/openai/codex-security/blob/action-v0.5.0/github-action/README.md), including the Linux x64 runner, sandbox, and authentication setup.

## Upgrade notes

- Deep Scan continues to use the Action's `max-time-hours` input. The CLI's new `--max-time` option uses minutes; it is not an Action input.

- Upgrading from `action-v0.3.0` also includes the [0.4.0 CLI changes](https://github.com/openai/codex-security/releases/tag/npm-v0.4.0). Review those notes and the [0.5.0 upgrade guidance](https://github.com/openai/codex-security/releases/tag/npm-v0.5.0#upgrade-notes) if you maintain custom CLI or plugin workflows.

## Release assets

- [action-release-manifest.json](https://github.com/openai/codex-security/releases/download/action-v0.5.0/action-release-manifest.json) records the CLI version and integrity, source and Action commits, and bundle hashes.

- [action-sbom.cdx.json](https://github.com/openai/codex-security/releases/download/action-v0.5.0/action-sbom.cdx.json) contains the Action's CycloneDX software bill of materials.

````
