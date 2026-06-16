# Workspace Setup — Connect to the Hackathon Workspace

Every team member needs a working `hackathon` Databricks CLI profile before running any commands or using Claude Code assistance.

## Prerequisites

- Databricks CLI `1.0.0+` — install with `brew install databricks` (Mac) or see [docs](https://docs.databricks.com/dev-tools/cli/install.html)
- You have been added to the workspace by Yishen — if not, ask him first

## Create the `hackathon` profile

Run this command and follow the browser prompt to authenticate:

```bash
databricks configure --host https://dbc-728fcaa0-4c43.cloud.databricks.com --profile hackathon
```

This opens a browser OAuth flow. Log in with the same account Yishen added to the workspace.

> **If your machine has no browser** (e.g. a remote server), append `--no-browser` and follow the device-code instructions printed to the terminal.

## Verify the profile

```bash
databricks auth profiles
```

You should see:

```
Name        Host                                       Valid
hackathon   https://dbc-728fcaa0-4c43.cloud.databricks.com   YES
```

Then confirm your identity:

```bash
databricks current-user me --profile hackathon
```

Expected output includes your email address. If it errors, re-run the `configure` step.

## Make `hackathon` the default for this project (optional but recommended)

Create a `.databrickscfg` override scoped to this directory so you never need to pass `--profile`:

```bash
# in the repo root
echo 'DATABRICKS_CONFIG_PROFILE=hackathon' >> .env
```

Or set it in your shell session:

```bash
export DATABRICKS_CONFIG_PROFILE=hackathon
```

Claude Code also picks up `DATABRICKS_CONFIG_PROFILE` from the environment, so setting it means every CLI command and skill invocation targets the right workspace automatically.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Valid: NO` after configure | Try `databricks auth login --profile hackathon` to re-authenticate |
| `403 Forbidden` on CLI commands | Ask Yishen to verify your account has been added to the workspace |
| `databricks: command not found` | Re-install CLI: `brew install databricks` or follow the [official guide](https://docs.databricks.com/dev-tools/cli/install.html) |
| OAuth loop never completes | Try `--no-browser` and use the device-code flow |
