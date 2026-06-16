# agent/ — Vector Search provisioning

Owns the **single AI artifact** Track 3 needs: a Databricks-managed embedding
endpoint and a delta-sync index over `workspace.facilitylens_gold.facility_index_source`.

| Artifact                                                      | Purpose                                       |
|---------------------------------------------------------------|-----------------------------------------------|
| `facilitylens-vs-endpoint`                                    | Hosts the index                               |
| `workspace.facilitylens_gold.facilitylens_facility_index`     | Delta-sync index over `facility_index_source` |

Source schema lives in `docs/context/gold-design.md §5`. The earlier
MAS-supervisor + KA + UC-function layer (`vs_setup.py`,
`agent_bricks_setup.py`, `ds1_setup.py`, `DESIGN.md`, `APP_INTEGRATION.md`)
was deleted on 2026-06-16 — it targeted the obsolete
`workspace.facilitylens.*` single-schema layout and is not part of T3 v1.
T1/T2/T4 read silver/gold directly via `app/db.py`; T3 calls Vector Search
directly from `app/agents.py`.

## One-time setup

```bash
cd agent
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Authentication uses the `hackathon` CLI profile.

## Provisioning

Both commands are idempotent.

```bash
DATABRICKS_CONFIG_PROFILE=hackathon ./.venv/bin/python vs_setup_v2.py endpoint
DATABRICKS_CONFIG_PROFILE=hackathon ./.venv/bin/python vs_setup_v2.py index
```

The index initial sync takes ~5–10 min for ~9,863 rows; the script polls
until `READY`.

## Re-syncing after gold rebuild

`facility_index_source` has CDF enabled, so the delta-sync index picks up
row-level changes automatically. If `embedding_text` itself changes (rare —
only if the silver text-cleaning rules change), drop and re-create the
index.

## Files

| File                | Purpose                                                    |
|---------------------|------------------------------------------------------------|
| `vs_setup_v2.py`    | Endpoint + delta-sync index provisioning (Databricks SDK)  |
| `requirements.txt`  | `databricks-sdk>=0.40.0`                                   |
| `.venv/`            | uv-managed venv (do not commit)                            |
