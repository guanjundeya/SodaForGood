# DevHub Recipe — Hackathon App with Synced Dataset

Source: https://developers.databricks.com/templates/hackathon-app-with-synced-dataset

## What this recipe builds

- A Databricks App running on Lakebase Postgres
- The hackathon dataset continuously synced from Unity Catalog into Lakebase for sub-10ms reads
- An app reading live hackathon data from Lakebase

The hackathon dataset is the Unity Catalog catalog added from the hackathon Marketplace listing; its name contains the event identifier (e.g. `dais_2026`).

---

## How to use this recipe with Claude Code

Paste the block below into a new Claude Code chat session when you want Claude to walk you through implementing this recipe. Claude will ask clarifying questions before touching any code.

---

```
# About DevHub

This prompt originates from DevHub — the developer hub for building data apps and AI agents on the Databricks developer stack: Lakebase (managed serverless Postgres), Agent Bricks (production AI agents), Databricks Apps (secure serverless hosting for internal apps), and AppKit (the open-source TypeScript SDK that wires them together).

- Website: https://developers.databricks.com
- GitHub: https://github.com/databricks/devhub

A complete index of every DevHub doc and template is at https://developers.databricks.com/llms.txt

# Working with DevHub prompts

Read the entire prompt before executing any steps. Do not infer or assume when provisioning Databricks resources — ask whether to create new resources or reuse existing ones.

# Team context (read this first)

- We are a 4-person team collaborating on this repo.
- Workspace: https://dbc-728fcaa0-4c43.cloud.databricks.com
- Profile: hackathon (all team members should have this configured — see docs/workspace-setup.md)
- All team members use Claude Code with Databricks agent skills installed (see docs/setup.md).
- Before running any CLI commands, verify skills with: databricks aitools version
- Always use --profile hackathon for CLI commands.
- Confirm catalog/schema/Lakebase names with the team before creating new resources.

# Recipe goal

title: "Hackathon App with Synced Dataset"
url: https://developers.databricks.com/templates/hackathon-app-with-synced-dataset
summary: "Scaffold a Databricks App backed by Lakebase and continuously sync the hackathon dataset from Unity Catalog into Lakebase for sub-10ms reads."

When done, we will have:
- A Databricks App running on Lakebase Postgres
- The hackathon dataset continuously synced from Unity Catalog into Lakebase for sub-10ms reads
- An app reading the live hackathon data from Lakebase

The hackathon dataset is the Unity Catalog catalog added from the hackathon Marketplace listing (name contains the event identifier, e.g. "dais 2026").

Please start by asking me one question: are we integrating this into the existing repo, starting fresh, or just exploring the pattern?
```

---

## Reference links

- [Apps & Agents for Good 2026 hackathon](https://developers.databricks.com/hackathon/apps-agents-for-good-2026)
- [DevHub llms.txt index](https://developers.databricks.com/llms.txt)
- [AppKit GitHub](https://github.com/databricks/devhub)
- [Lakebase docs](https://docs.databricks.com/en/database/index.html)
- [Databricks Apps docs](https://docs.databricks.com/en/dev-tools/databricks-apps/index.html)
