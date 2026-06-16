# agent/ — AI Services Layer

> ⚠️ **Stale.** This layer was built against the pre-redesign gold schema
> (old column names: `facility_id`, `district_name`, `state_ut`,
> `n_fields_populated`, `resolved_state_nfhs`, etc.) and the old
> `workspace.facilitylens` single-schema layout. The canonical schema now
> lives in `workspace.facilitylens_silver.facilities_enriched` and
> `workspace.facilitylens_gold.{trust_scores, district_desert_scores,
> data_quality_report, facility_index_source}` — see
> `docs/context/gold-design.md`. Track 3 (referral) and Track 4 (data
> readiness) will be redesigned against the new contract; until then the
> app pages for `/referral` and `/data-readiness` render "Coming soon"
> stubs and these UC functions / MAS endpoint should be considered
> deferred.

Owns the AI artifacts that sit on top of the gold tables. Strict consumer of `scripts/silver/*.sql` + `scripts/gold/*.sql` — never writes them.

| Artifact | Status | Used by app for |
|---|---|---|
| `workspace.facilitylens.facility_index_source` | ✅ Delta + CDF | Vector Search source |
| `facilitylens-vs-endpoint` | ✅ ONLINE | hosts the index |
| `workspace.facilitylens.facilitylens_facility_index` | ⏳ delta-sync (initial sync may take 5–10 min) | semantic referral search |
| `workspace.facilitylens.fn_trust_lookup(p_facility_id)` | ✅ | Track 1 — score + raw cited text |
| `workspace.facilitylens.fn_referral_search(p_query_text, p_state)` | ✅ (needs VS ready) | Track 3 — top-3 trust-weighted matches |
| `workspace.facilitylens.fn_desert_lookup(p_district, p_state)` | ✅ | Track 2 — desert score + factors |
| `workspace.facilitylens.fn_data_quality_lookup(p_column_name)` | ✅ | Track 4 — column reliability + recommendation |
| `facilitylens-mas-supervisor` | ✅ created (4 sub-agents) | one URL the app calls for everything |

> **Knowledge Assistant note.** We dropped the separate KA tile — see `DESIGN.md` §"Citations". `manage_ka` requires a UC Volume of documents, not a VS index. Citations are delivered by `fn_trust_lookup` (returns raw `capability`/`procedure`/`description`) plus supervisor instructions that enforce verbatim quotes and "This facility CLAIMS to…" prefixes.

## Boundary with the data team

```
scripts/silver/*  →  scripts/gold/*  ──READ──▶  agent/  →  REST: VS_ENDPOINT_URL, MAS_ENDPOINT_URL
```

If the data team renames a column in `facilities_enriched`, fix the `SELECT` list in `vs_setup.py::_ensure_source_table` and the relevant UC function bodies in `agent_bricks_setup.py`.

## Files

| File | Purpose |
|---|---|
| `DESIGN.md` | Full design — architecture, data contracts, decisions |
| `APP_INTEGRATION.md` | How the app team should change `app/agents.py` + `app/app.yaml` to match the deployed AI layer |
| `ds1_setup.py` | Orchestrator: `preflight \| vs \| agents \| all` |
| `vs_setup.py` | Source projection + VS endpoint + delta-sync index (Databricks SDK) |
| `agent_bricks_setup.py` | UC function DDL + MAS config returned for the MCP step |
| `requirements.txt` | `databricks-sdk>=0.40.0` |
| `.venv/` | uv-managed venv (do not commit) |

## One-time setup

```bash
cd agent
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Authentication: uses the `hackathon` CLI profile via `DATABRICKS_CONFIG_PROFILE=hackathon`. Verify with:

```bash
databricks --profile hackathon current-user me | head -3
```

## Provisioning

All steps are idempotent. Run from the `agent/` directory.

### 1. Pre-flight (~30 s)

```bash
DATABRICKS_CONFIG_PROFILE=hackathon ./.venv/bin/python ds1_setup.py preflight
```

Verifies: `ai_classify` works · VS API reachable · all four gold tables exist (`facilities_enriched`, `trust_scores`, `district_desert_scores`, `data_quality_report`) · schema is writable.

### 2. Vector Search (~5–10 min on first run)

```bash
DATABRICKS_CONFIG_PROFILE=hackathon ./.venv/bin/python ds1_setup.py vs
```

Creates `facility_index_source` (CDF on), `facilitylens-vs-endpoint`, and the delta-sync index. Re-running upserts. Initial sync runs in the background — query status with:

```bash
databricks --profile hackathon vector-search-indexes get-index workspace.facilitylens.facilitylens_facility_index | grep -E '"ready"|"message"|"indexed_row_count"'
```

Index is usable when `"ready": true`.

### 3. UC functions + MAS supervisor

```bash
# Step 3a — UC function DDL (instant; idempotent CREATE OR REPLACE)
DATABRICKS_CONFIG_PROFILE=hackathon ./.venv/bin/python ds1_setup.py agents
```

Step 3b — MAS supervisor. We use the Databricks Agent Bricks MCP tool (the public SDK doesn't yet expose `manage_mas`). The `agent_bricks_setup.mas_config()` function returns the exact agents/instructions/examples payload — already provisioned for this workspace as `facilitylens-mas-supervisor`. To re-provision after edits to `_mas_agents_config()`:

```python
# from a Claude Code session with MCP databricks server connected:
from agent_bricks_setup import mas_config
import json; print(json.dumps(mas_config(), indent=2))
# → paste fields into mcp__databricks__manage_mas(action="create_or_update", ...)
```

### One-shot

```bash
DATABRICKS_CONFIG_PROFILE=hackathon ./.venv/bin/python ds1_setup.py all
# Then run the MCP manage_mas step (3b) once on the orchestrator host.
```

## Validation

Run these against the `hackathon` warehouse — each one validates one track end-to-end. All four UC functions are validated; replace the example IDs with whatever returns from your `trust_scores` table.

```sql
-- Track 1 — Trust score + raw cited text in one round-trip
SELECT facility_id, name, ROUND(overall_score, 1) AS score,
       n_sources, n_fields_populated, consistency_flag,
       SUBSTR(capability, 1, 80) AS cap_excerpt, evidence_summary
FROM workspace.facilitylens.fn_trust_lookup('64f2848d-e9df-4e74-956d-ab95a1537040');

-- Track 2 — Desert lookup
SELECT district_name, state_ut, facility_count,
       ROUND(avg_trust_score, 1) AS trust,
       ROUND(health_burden_index, 3) AS burden,
       ROUND(desert_score, 3) AS desert, desert_tier
FROM workspace.facilitylens.fn_desert_lookup('KAMRUP', 'ASSAM');

-- Track 3 — Referral search (requires VS index ready)
SELECT name, address_city, resolved_state_nfhs,
       ROUND(overall_score, 1) AS trust, ROUND(similarity, 3) AS sim
FROM workspace.facilitylens.fn_referral_search('maternal care', 'Rajasthan');

-- Track 4 — Data quality lookup
SELECT * FROM workspace.facilitylens.fn_data_quality_lookup('numberDoctors');
```

End-to-end MAS test (4 tracks, one prompt each):

```bash
TOKEN=$(databricks --profile hackathon auth token | jq -r .access_token)
URL="https://dbc-728fcaa0-4c43.cloud.databricks.com/serving-endpoints/mas-ec9865c6-endpoint/invocations"

# Track 1 — Trust
curl -sS -X POST "$URL" -H "Authorization: Bearer $TOKEN" \
  -d '{"input":[{"role":"user","content":"Tell me about facility 64f2848d-e9df-4e74-956d-ab95a1537040"}]}'

# Track 2 — Desert
curl -sS -X POST "$URL" -H "Authorization: Bearer $TOKEN" \
  -d '{"input":[{"role":"user","content":"Is Kamrup district in Assam underserved?"}]}'

# Track 3 — Referral (requires VS index ready)
curl -sS -X POST "$URL" -H "Authorization: Bearer $TOKEN" \
  -d '{"input":[{"role":"user","content":"Find a facility for cardiac surgery in Maharashtra"}]}'

# Track 4 — Data Readiness
curl -sS -X POST "$URL" -H "Authorization: Bearer $TOKEN" \
  -d '{"input":[{"role":"user","content":"How reliable is the numberDoctors column?"}]}'
```

## What the app team needs

After provisioning, the App reads:

```
VS_ENDPOINT_URL=https://dbc-728fcaa0-4c43.cloud.databricks.com/api/2.0/vector-search/endpoints/facilitylens-vs-endpoint
VS_INDEX_NAME=workspace.facilitylens.facilitylens_facility_index
MAS_ENDPOINT_URL=https://dbc-728fcaa0-4c43.cloud.databricks.com/serving-endpoints/mas-ec9865c6-endpoint/invocations
MAS_TOKEN=<workspace PAT or OAuth token>
```

> Note: the MAS endpoint name is auto-generated from the supervisor's tile_id (`mas-<short-tile-id>-endpoint`). If you re-create the supervisor with a different tile_id, this URL changes. Look it up with `databricks --profile hackathon serving-endpoints list --output json | grep mas-`.

`app/agents.py` already reads these and falls back to direct VS calls if MAS is unavailable.

### MAS request schema

The supervisor endpoint expects OpenAI Responses-style `input`, not chat-completion `messages`:

```json
{"input": [{"role": "user", "content": "How reliable is the numberDoctors column?"}]}
```

Output: `data["output"][-1]["content"][0]["text"]` is the final assistant message.

## Idempotency

Re-running any step is safe:
- `CREATE OR REPLACE TABLE` for the source projection
- `find_by_name → update` (or sync trigger) for the VS endpoint and index
- `CREATE OR REPLACE FUNCTION` for the UC functions
- MCP `manage_mas` action `create_or_update` for the supervisor
