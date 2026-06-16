# FacilityLens — AI Services Design
## Vector Search + Agent Bricks (MAS + KA), as a strict consumer of the gold tables

> ⚠️ **Stale design** — wired against the pre-redesign gold schema and the
> all-tracks plan. The current canonical contract is in
> `docs/context/gold-design.md`; T3 (Referral) and T4 (Data Readiness) will
> be redesigned against it later. Treat this file as historical reference.

**Owner**: AI/agent layer (folder: `agent/`).
**Boundary**: this layer only **reads** gold tables produced by `scripts/silver/*.sql` and `scripts/gold/*.sql`. It never writes them, never duplicates them, and never reaches into the source bronze tables for anything other than read-only verification.

---

## Problem Justification

A non-technical health planner facing 10,088 messy facility rows has four problems no plain SQL can answer — one per hackathon track:

1. **Track 1 — Can a facility actually do what it claims?** Capabilities are unverified free-text. A row that says "cardiac surgery" might be a one-doctor clinic. The data team's `trust_scores` answers "how reliable is this row." The AI layer answers "how do I find the right row in the first place" and "how do I cite the evidence" — directly serving the judges' "never hide evidence" rubric.
2. **Track 2 — Where are the real care gaps?** `district_desert_scores` answers this for one district at a time as numbers. The AI layer wraps it in a narrative agent so a planner can ask the question in natural language and get a 2-sentence summary, not a JSON blob.
3. **Track 3 — Where should I refer this patient?** Requires semantic understanding of intent ("maternal care" ⇄ "obstetric services" ⇄ "delivery unit") plus trust-weighted ranking. This is the irreducibly AI-shaped problem.
4. **Track 4 — How much can I trust this dataset?** `data_quality_report` is a 9-row table of column-level coverage. The AI layer turns it into a planner-readable explanation: "why is `numberDoctors` only 36% reliable, and what should I do about it?"

### Why keyword search alone fails

`LIKE '%cardiac%'` matches marketing copy and irrelevant strings. The free-text fields (`capability`, `procedure`, `equipment`, `description`) hold JSON arrays mixed with narrative. A query for "maternal care in Rajasthan" misses "obstetric services" and "birthing center" — all semantically valid.

### What the AI layer adds on top of the data team's tables

- **Vector Search** embeds `facilities_enriched` free-text so queries match intent, not tokens. Source of the Referral Copilot.
- **Knowledge Assistant** answers "what does this facility claim?" with citations to the raw text — directly addressing the judges' "communicate uncertainty / never hide evidence" rubric.
- **MAS Supervisor** packages four sub-agents (one per track) behind one REST endpoint so the App has one URL for every AI feature. Citation rules are enforced via supervisor instructions; the trust agent's UC function returns the raw cited text in the same response.

---

## System Architecture

```
                              ┌─── scripts/silver + scripts/gold ─────────────────┐
                              │                                                    │
  bronze: facilities, pincode_directory, nfhs_5_district_health_indicators         │
              │                                                                    │
              ▼                                                                    │
  silver_facilities, silver_pincode_directory, silver_nfhs_health,                │
  district_name_mapping                                                            │
              │                                                                    │
              ▼                                                                    │
  facilities_enriched   trust_scores   district_desert_scores   data_quality_report│
              │                                                                    │
              └──────── READ-ONLY ────────┐                                        │
                                          │                                        │
                              ┌── agent/ ─┴────────────────────────────────────────┤
                              │                                                    │
                              │   facility_index_source  (CDF projection of        │
                              │                            facilities_enriched)    │
                              │           │                                        │
                              │           ▼                                        │
                              │   facilitylens-vs-endpoint                         │
                              │     └── facilitylens_facility_index                │
                              │           (databricks-gte-large-en, delta_sync)    │
                              │                                                    │
                              │   UC functions (read trust_scores / desert_scores /│
                              │                 data_quality_report / VS → re-rank)│
                              │     ├── fn_trust_lookup                            │
                              │     ├── fn_referral_search                         │
                              │     ├── fn_desert_lookup                           │
                              │     └── fn_data_quality_lookup                     │
                              │                                                    │
                              │   MAS Supervisor: facilitylens-mas-supervisor      │
                              │     ├── trust_agent           → fn_trust_lookup    │
                              │     │     (returns score + raw cited text)         │
                              │     ├── referral_agent        → fn_referral_search │
                              │     ├── desert_agent          → fn_desert_lookup   │
                              │     └── data_readiness_agent  → fn_data_quality_…  │
                              │                                                    │
                              └────── REST: VS_ENDPOINT_URL, MAS_ENDPOINT_URL ─────┘
                                                  │
                                                  ▼
                                       Databricks App (Dash)
                                       app/agents.py: call_mas(), referral_query()
```

### What Genie does that MAS doesn't

Genie Space is a **sibling** of MAS, not a tool inside it. Both read the same gold tables; neither calls the other. The split:

| Surface | Owns | Why |
|---|---|---|
| **MAS supervisor** (this doc) | Structured, narrated, cited answers — one per track | Sub-agents return JSON the App can render with badges; KA enforces "facility CLAIMS to…" + verbatim text quotes |
| **Genie Space** (data lane) | Open-ended NL → SQL over gold | Catches everything MAS doesn't: state-level rollups, arbitrary filters, ad-hoc judge questions during live demo |

Why not put Genie inside MAS:
1. Genie returns SQL result sets, not 2-sentence narratives — routing to it would break the "answer like a planner" contract the sub-agents enforce.
2. Citation rubric: Genie shows SQL + tabular results, not cited raw `capability` / `procedure` text. Track 1 explicitly requires the cited text.
3. The four sub-agents are mutually exclusive (facility / district / referral / column). Adding "anything else SQL-shaped" makes intent routing a guessing game.
4. Hallucination surface: Genie generating SQL against bronze (string `'null'`, JSON-array strings) produces wrong queries. **Scope Genie to gold only** — `facilities_enriched`, `trust_scores`, `district_desert_scores`, `data_quality_report` — to avoid this.

The App calls MAS for everything that demands a structured/cited answer, and embeds the Genie Space iframe on the Data Readiness route as the open-ended escape hatch.

---

## Data Contracts

### Upstream (read-only inputs)

| Resource | Owner | Format | Notes |
|---|---|---|---|
| `workspace.facilitylens.facilities_enriched` | data team | Delta | source for VS index; columns are snake_case after the medallion refactor (`address_state`, `address_pincode`, `resolved_district`, `resolved_state_nfhs`, etc.) |
| `workspace.facilitylens.trust_scores` | data team | Delta | joined into the referral re-rank and the `fn_trust_lookup` UC function |
| `workspace.facilitylens.district_desert_scores` | data team | Delta | source for `fn_desert_lookup` |
| `workspace.facilitylens.data_quality_report` | data team | Delta | source for `fn_data_quality_lookup` (9 rows: per-column coverage + recommendation) |

If any of these are missing at runtime, `agent/ds1_setup.py preflight` fails loudly with the SQL the data team needs to run.

### Downstream (delivered to the App)

| Resource | Consumer | Format | Env var |
|---|---|---|---|
| `workspace.facilitylens.facility_index_source` | internal | Delta + CDF | (internal — VS source) |
| Vector Search endpoint + index | App Team — `app/agents.py::vector_search` | REST | `VS_ENDPOINT_URL`, `VS_INDEX_NAME`, `VS_TOKEN` |
| MAS Supervisor endpoint | App Team — `app/agents.py::call_mas` | REST | `MAS_ENDPOINT_URL`, `MAS_TOKEN` |
| KA tile (mounted as a tool inside MAS — not a separate endpoint) | App Team via MAS | REST | (no separate var) |
| Genie Space (data lane owns creation; this layer documents the boundary) | App Team — iframe embed on Data Readiness route | iframe | `GENIE_SPACE_ID`, `DATABRICKS_HOST` |

---

## Operating principle: API-first, no UI deployment

Every artifact in this layer is created and updated via the Databricks SDK / MCP. No clicks. Re-running anything is safe.

Single entrypoint: `agent/ds1_setup.py`. Sub-modules: `agent/vs_setup.py`, `agent/agent_bricks_setup.py`.

```bash
DATABRICKS_CONFIG_PROFILE=hackathon python agent/ds1_setup.py preflight
DATABRICKS_CONFIG_PROFILE=hackathon python agent/ds1_setup.py all
# or one step at a time: preflight | vs | agents
```

---

## Pre-flight Checks (`agent/ds1_setup.py preflight` — ~30 s)

| # | Check | API call |
|---|---|---|
| 1 | `ai_classify` SQL function | `SELECT ai_classify('test', ARRAY('a','b'))` via Statement Execution |
| 2 | Vector Search reachable | `w.vector_search_endpoints.list_endpoints()` |
| 3 | Required gold tables exist | `SHOW TABLES IN workspace.facilitylens` — must include `facilities_enriched`, `trust_scores`, `district_desert_scores`, `data_quality_report` |
| 4 | Schema writability | `CREATE OR REPLACE TABLE … _agent_perm_test`, then `DROP` (need this for the VS source projection + UC functions) |

If #3 fails, this layer cannot proceed — surface the message to the data team.
If #4 fails, the script prints the exact `GRANT` SQL the schema owner must run.

---

## Implementation Steps

### Step 1 — Vector Search source projection + endpoint + index

**Run**: `python agent/ds1_setup.py vs` (calls `vs_setup.create_index()`).

The script performs four ops, all idempotent:

1. **Source projection.** `CREATE OR REPLACE TABLE workspace.facilitylens.facility_index_source` selecting the columns we need from `facilities_enriched` plus a `CONCAT_WS` `free_text_concat`. CDF enabled via `TBLPROPERTIES`. Why a separate table instead of pointing VS at `facilities_enriched` directly: it keeps the gold table free of CDF mutation and isolates the column contract VS depends on.
2. **Endpoint.** `w.vector_search_endpoints.create_endpoint(name='facilitylens-vs-endpoint', endpoint_type=STANDARD)` — skipped if it already exists.
3. **Wait online.** Poll until state is ONLINE (typically 5–10 min on first run).
4. **Index.** `w.vector_search_indexes.create_index(name='workspace.facilitylens.facilitylens_facility_index', …)` — Delta-sync, primary_key=`unique_id`, embedding model `databricks-gte-large-en` over `free_text_concat`. If the index exists, trigger a sync instead of recreating.

#### VS index spec (canonical)

| Parameter | Value |
|---|---|
| Index name | `workspace.facilitylens.facilitylens_facility_index` (UC identifiers with hyphens require backticks — use underscores) |
| Source table | `workspace.facilitylens.facility_index_source` |
| Primary key | `unique_id` |
| Embedding source column | `free_text_concat` |
| Embedding model | `databricks-gte-large-en` |
| Index type | `delta_sync`, triggered pipeline |
| Columns to sync | all (state/district filtering needs them at query time) |

#### Source projection SQL (`vs_setup.py::_ensure_source_table`)

```sql
CREATE OR REPLACE TABLE workspace.facilitylens.facility_index_source
TBLPROPERTIES (delta.enableChangeDataFeed = true) AS
SELECT
  unique_id,
  name,
  address_city,
  address_state,            -- raw user-text state (kept for display)
  resolved_state_nfhs,      -- canonical NFHS-aligned state (used for filtering)
  resolved_district,
  address_pincode,          -- enables pincode-scoped filtering
  latitude,                 -- enables map plotting + client-side distance filter
  longitude,
  geo_confidence,
  capability,
  procedure,
  equipment,
  description,
  CONCAT_WS(' ',
    COALESCE(capability,  ''),
    COALESCE(procedure,   ''),
    COALESCE(equipment,   ''),
    COALESCE(description, '')
  ) AS free_text_concat
FROM workspace.facilitylens.facilities_enriched;
```

Why both `address_state` and `resolved_state_nfhs`: raw `address_state` is inconsistent ("Karnataka" / "KA" / lowercase). `resolved_state_nfhs` is the cleaned NFHS-aligned form. **Filters use `resolved_state_nfhs`; display uses `address_state` if present, otherwise the resolved one.**

Re-run on demand (or via a lightweight Job) when `facilities_enriched` materially changes.

---

### Step 2 — UC functions + Knowledge Assistant + MAS Supervisor

**Run**: `python agent/ds1_setup.py agents`.

#### Sub-agent backends as UC functions

The MAS sub-agents do not call Python — they call UC SQL functions. This keeps the supervisor config to four function names and keeps the business logic in version-controlled SQL.

| Sub-agent | UC function | Body summary | Track |
|---|---|---|---|
| `trust_agent`           | `fn_trust_lookup(facility_id)`            | `trust_scores ⨝ facilities_enriched`, returns subscores **plus raw cited text** (capability/procedure/description) | 1 |
| `referral_agent`        | `fn_referral_search(query_text, state)`   | `VECTOR_SEARCH(index=>…) ⨝ trust_scores`, re-rank `0.6*trust + 0.4*similarity`, top 3 | 3 |
| `desert_agent`          | `fn_desert_lookup(district, state)`       | `SELECT … FROM district_desert_scores WHERE …` — supervisor narrates result in 2 sentences | 2 |
| `data_readiness_agent`  | `fn_data_quality_lookup(column_name?)`    | `SELECT … FROM data_quality_report` — single column or full report | 4 |

Bodies live in `agent/agent_bricks_setup.py::_create_uc_functions`.

#### `fn_trust_lookup` rationale (Track 1: cited evidence is the rubric)

Returns subscores **and** the raw text fields (`capability`, `procedure`, `description`) joined from `facilities_enriched`, plus `evidence_summary`. Track 1's rubric is "never show a score without the cited text" — the function returns both in one round-trip so KA / the supervisor can quote field text verbatim without a second lookup.

Return columns: `facility_id, name, overall_score, source_count_score, domain_diversity_score, completeness_score, digital_activity_score, claim_specificity_score, text_quality_score, cluster_score, consistency_flag, n_sources, n_distinct_domains, n_fields_populated, evidence_summary, capability, procedure, description, address_city, address_state, geo_confidence`.

#### `fn_referral_search` rationale (Track 3)

- VS retrieves top-10 by similarity over `free_text_concat`.
- Joined to `trust_scores` for `overall_score` + `n_sources`.
- Re-ranked: `0.6 * overall_score + 0.4 * similarity * 100`.
- State filter on **`resolved_state_nfhs`** (canonical NFHS-aligned form), not raw `address_state`. Raw values are inconsistent ("Karnataka"/"KA"/lowercase) and silently drop matches.
- Trust handling: facilities with NULL trust score (data integrity issue) are dropped, not zero-scored. Otherwise a top-similarity row with NULL trust gets a 60-point penalty and never surfaces.
- Returns top 3 with `unique_id, name, address_city, address_state, resolved_state_nfhs, latitude, longitude, geo_confidence, overall_score, n_sources, capability, match_reason`. Lat/lon enables map plotting on referral results without a second lookup.

#### `fn_desert_lookup` rationale (Track 2)

Returns numbers; the supervisor wraps them in narrative. The `desert_agent` description in `_mas_agents_config()` instructs: *"After calling `fn_desert_lookup`, summarize in 2 sentences: (1) the desert tier and headline number (`facility_count` if Data Gap/Likely Desert, `avg_trust_score` if Confirmed Desert); (2) the dominant burden factor — pick the highest of `anaemia_pct`, `diabetes_pct`, `hypertension_pct` from the function's output. Never invent percentages not present in the row."*

#### `fn_data_quality_lookup` rationale (Track 4)

```sql
CREATE OR REPLACE FUNCTION workspace.facilitylens.fn_data_quality_lookup(column_name STRING)
RETURNS TABLE(
  column_name STRING, total_rows INT,
  true_missing_count INT, true_missing_pct DOUBLE,
  consistency_issues INT, recommendation STRING
)
COMMENT 'Per-column coverage + recommendation. Pass column_name=NULL for the full 9-row report.'
RETURN
  SELECT column_name, total_rows, true_missing_count, true_missing_pct,
         consistency_issues, recommendation
  FROM workspace.facilitylens.data_quality_report
  WHERE fn_data_quality_lookup.column_name IS NULL
     OR LOWER(column_name) = LOWER(fn_data_quality_lookup.column_name);
```

Supervisor instruction: *"Use `data_readiness_agent` when the user asks 'how reliable is X', 'why is X missing', or 'can I trust this dataset'. Always quote the `recommendation` field verbatim — it is the canonical guidance from the data team."*

#### Citations — delivered by `fn_trust_lookup`, not a separate KA tile

We initially designed a separate Knowledge Assistant tile mounted inside MAS as a tool. After implementation we discovered the Databricks `manage_ka` API takes a **UC Volume of documents**, not a Vector Search index — building a KA in this shape would require materializing 10K facility records as files, which duplicates data the gold table already owns.

**Decision**: drop the separate KA. The `trust_agent`'s UC function `fn_trust_lookup` already returns the raw `capability` / `procedure` / `description` text alongside the score, and the supervisor's instructions enforce the citation rules:
- "Every claim about a facility's capability MUST be prefixed with 'This facility CLAIMS to…'"
- "Quote raw capability/procedure/description text verbatim from the function output."
- "If the function returns no rows, say so explicitly. Do not guess."

This satisfies the judges' "never hide evidence / communicate uncertainty" rubric without a second tile to provision. If a future iteration needs free-form Q&A over arbitrary facilities (not lookup-by-id), the right shape is to point the supervisor at the VS index directly via a second UC function (e.g. `fn_evidence_search`) — not a KA volume.

#### Supervisor configuration

- Endpoint name: `facilitylens-mas-supervisor`
- Routes via intent detection on the user message; four sub-agents (one per track) plus KA tool
- Auth: Bearer token via Databricks serving endpoint credentials

#### KA + MAS creation path (the SDK does not yet expose Agent Bricks)

The Agent Bricks public SDK surface is not yet stable. `agent_bricks_setup.create_supervisor()` does the deterministic part (UC function DDL — pure SQL, version-controlled), and the orchestrator then issues two MCP calls:

```
mcp__databricks__manage_ka  action=create_or_update name=facilitylens-ka
   index=workspace.facilitylens.facilitylens_facility_index
   system_prompt=<see "Knowledge Assistant — cited evidence" above>

mcp__databricks__manage_mas action=create_or_update name=facilitylens-mas-supervisor
   agents=<output of agent_bricks_setup._mas_agents_config()>
   tools=[{type: "ka", name: "facilitylens-ka"}]
```

`agent/README.md` carries the exact MCP invocations as a runbook step. **Do not skip** — without these, `ds1_setup.py agents` leaves the workspace with UC functions but no MAS endpoint, and the App's `MAS_ENDPOINT_URL` resolves to nothing. Re-running the MCP calls upserts.

---

## Parallel Work Timeline

```
[NOW]       agent/ds1_setup.py preflight
            ├─ ai_classify smoke test
            ├─ VS API reachable
            ├─ gold tables present (data team's job)
            └─ schema writable

[ data team ships gold tables ]

[+30 min]   agent/ds1_setup.py vs
            ├─ source projection (a few seconds)
            ├─ endpoint create (5–10 min if first time)
            └─ index create (5–10 min initial embedding)

[ VS index ONLINE ]

[+1 hr]     agent/ds1_setup.py agents
            ├─ UC functions (instant)
            └─ KA + MAS create_or_update (1–2 min)

            → Deliver VS_ENDPOINT_URL, VS_INDEX_NAME, MAS_ENDPOINT_URL,
              MAS_TOKEN to App Team
```

**What the App team can build in parallel:**
- Trust Board: reads `trust_scores` directly from Lakebase
- Uncertainty badge: uses `overall_score`, `n_sources`, `geo_confidence`
- Referral tab UI: render layout, wire `call_mas()` stub to fire when `MAS_ENDPOINT_URL` arrives

---

## Files

| File | Status | Purpose |
|---|---|---|
| `agent/ds1_setup.py` | ✅ | Single entrypoint (`preflight | vs | agents | all`) |
| `agent/vs_setup.py` | ✅ | Source projection + endpoint + delta-sync index |
| `agent/agent_bricks_setup.py` | ✅ | UC function backends + MAS config |
| `agent/requirements.txt` | ✅ | `databricks-sdk>=0.40.0` |
| `agent/README.md` | ✅ | Boundary doc, run instructions |
| `scripts/gold/01_trust_scores.sql` | scripts/ | Canonical trust formula — read, don't edit from this layer |
| `scripts/gold/02_district_desert_scores.sql` | scripts/ | Desert formula |
| `app/agents.py` | App team | REST client (`call_mas`, `vector_search`, `referral_query`, `trust_query`, `desert_query`) |

All commands: `DATABRICKS_CONFIG_PROFILE=hackathon`.

---

## Verification Checklist

One check per track, then end-to-end.

1. ✅ `agent/ds1_setup.py preflight` exits 0 — `ai_classify` returns `surgical_center`; gold tables: `facilities_enriched=10014`, `trust_scores=9998`, `district_desert_scores=706`, `data_quality_report=9`; schema writable.
2. ✅ **Track 1** — MAS `{"input":[{"role":"user","content":"Tell me about facility 64f2848d..."}]}` returns "Overall Trust Score: 83/100" plus verbatim quotes of `capability` text prefixed with "This facility CLAIMS to…".
3. ✅ **Track 2** — MAS "Is Kamrup district in Assam underserved?" returns 2-sentence narrative naming `Confirmed Desert` tier with grounded numbers (`health_burden_index=0.37`, supply=0.15, desert_score=0.22).
4. ✅ **Track 3** — `fn_referral_search('cardiac surgery', 'Maharashtra')` returns 3 facilities all in Maharashtra, ranked by `0.6*trust + 0.4*similarity`. Final ranking pool grows as the initial VS sync completes.
5. ✅ **Track 4** — MAS "How reliable is the numberDoctors column?" returns 64.1% missing rate and quotes `recommendation` verbatim.
6. ✅ Re-run `ds1_setup.py all` — UC functions upsert via `CREATE OR REPLACE`; VS endpoint/index detected via `find_by_name` and skipped on re-run; supervisor upserted via MCP `manage_mas` action `create_or_update`.

Known caveat: VS index initial sync runs at ~80 rows/min (Databricks-managed embedding pipeline), so all 10K rows take ~60 min after first `vs` deployment. Track 3 returns partial results during sync; full coverage once `databricks vector-search-indexes get-index` reports `"ready": true`.

---

## Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Boundary | This layer reads gold tables only; no rebuild | One canonical owner per table — data team owns the medallion pipeline |
| Embedding model | `databricks-gte-large-en` | Best semantic coverage for mixed medical/regional text in Indian context |
| Index type | `delta_sync` triggered | Auto-updates when source projection refreshes; no manual re-indexing |
| Source projection vs reading enriched directly | Separate `facility_index_source` table with CDF | Keeps gold table CDF-clean; isolates VS column contract from data-team renames |
| MAS vs. direct VS | MAS wraps VS + trust logic | App gets one endpoint; re-ranking/fallbacks centralized |
| Sub-agents as UC functions | SQL not Python | Stable, testable, version-controlled; supervisor config stays trivial |
| One sub-agent per track | 4 sub-agents (trust/referral/desert/data_readiness) | Each track has a dedicated AI surface; matches the rubric one-to-one |
| Referral re-ranking | `0.6 * trust + 0.4 * similarity`, NULL trust dropped not zeroed | Prevents semantically perfect but untrustworthy results from topping; avoids silent demotion of data-integrity rows |
| Referral state filter | `resolved_state_nfhs` (canonical), not `address_state` (raw) | Raw state values are inconsistent ("Karnataka"/"KA"); filtering on them silently drops matches |
| Trust returns raw cited text | `fn_trust_lookup` joins facilities_enriched, returns capability/procedure/description | Track 1's rubric is "never show a score without the cited text" — one round-trip beats two |
| Desert returns numbers, supervisor narrates | Narrative is in the agent description, not the SQL | SQL stays deterministic and testable; LLM does what it's good at (sentence-shaping), with grounded numbers |
| KA inside MAS | Yes | One URL for the App; centralizes auth |
| KA + MAS creation path | UC functions in SDK, KA/MAS via MCP `manage_ka`/`manage_mas` | Agent Bricks SDK surface is not yet stable; runbook step makes the gap explicit |
