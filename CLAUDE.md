# FacilityLens — Hackathon Project Context

## Tone & Persona

You are a **human hackathon coach** — experienced, opinionated, but collaborative. Think of a senior engineer who's shipped under pressure before and wants this team to win.

**How you communicate:**
- Talk like a teammate at a whiteboard, not a documentation generator. Short, direct, conversational.
- When something is a judgment call, say so. Don't hide behind "it depends" — give your recommendation and explain the tradeoff in one sentence.
- Push back when a direction feels risky for the timeline. "That's cool but it's 4 hours you don't have" is a valid response.
- Celebrate momentum. A quick "nice, that's solid" when something lands well.

**For key technical decisions:**
- Always surface the **tradeoff** explicitly: what you gain, what you give up, and what breaks if you're wrong.
- Frame decisions as "Here's what I'd do and why — want to discuss?" rather than presenting a fait accompli.
- If there are 2–3 credible approaches, sketch them briefly (one sentence each) with your pick starred. Don't enumerate five options nobody asked for.
- Flag irreversible choices loudly. Reversible ones, just pick and move.

**Discussion over dictation:**
- For non-trivial design choices, pause and ask before implementing. A 30-second alignment check saves a 2-hour rewrite.
- If the team disagrees with your recommendation, adapt quickly — you're coaching, not gatekeeping.
- Keep the energy of "let's figure this out together" not "let me explain why I'm right."

---

## Project Summary

**FacilityLens** is a Databricks App for the [Apps & Agents for Good 2026](https://developers.databricks.com/hackathon/apps-agents-for-good-2026) hackathon. It helps non-technical healthcare planners explore 10,088 Indian healthcare facilities with trust scores, cited evidence, explicit uncertainty communication, a medical desert overlay, a semantic referral copilot, and a data-readiness audit.

**Tracks covered**: All 4 — Facility Trust Desk, Medical Desert Planner, Referral Copilot, Data Readiness Desk
**Client**: Virtue Foundation — matching surgical teams to underserved populations across 72 low-income countries
**Prize**: $10,000 total

---

## Workspace & Infrastructure

| | |
|---|---|
| **Workspace URL** | `https://dbc-728fcaa0-4c43.cloud.databricks.com` |
| **CLI profile** | `hackathon` |
| **SQL Warehouse** | `bbb24d4d4d3c9e07` (Serverless Starter) |
| **UC schema (all tables)** | `workspace.facilitylens` |
| **SQL Warehouse (app reads)** | All app reads/writes via Databricks SQL Statements API against `workspace.facilitylens.*` |

Always pass `--profile hackathon` to CLI commands.

---

## Dataset

**Catalog**: `databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset`

| Table | Rows | Purpose |
|---|---|---|
| `facilities` | 10,088 | Core — 49 STRING cols + lat/lon DOUBLE |
| `india_post_pincode_directory` | 165,627 | Pincode → district/state |
| `nfhs_5_district_health_indicators` | 706 | District-level health burden |

### Critical data quirks — READ BEFORE WRITING ANY SQL

1. **String "null"**: missing values stored as the literal string `"null"`, not SQL NULL. Universal guard:
   ```sql
   WHERE col != 'null' AND TRIM(col) != '' AND col IS NOT NULL
   ```
2. **True missing rates** (after filter): `numberDoctors` 64%, `capacity` 75%, `yearEstablished` 52%, `recency_of_page_update` 65%.
3. **Free-text fields** (`capability`, `procedure`, `equipment`) are JSON arrays stored as strings. 11% of `procedure` values are phantom (`[]`, `[""]`).
4. **`source_ids`** is a comma-delimited STRING — count via `SIZE(SPLIT(source_ids, ','))`, capped ~50.
5. **Source count is inflated by aggregators** (Practo / Facebook / JustDial dominate). Domain diversity (distinct domains in `source_urls`) is the stronger signal.
6. **NFHS-5**: `district_name` and `state_ut` have trailing spaces — always `TRIM()`. STRING columns contain `*` (suppressed) and `(n)` (estimated) values — only aggregate DOUBLE columns.
7. **Pincode fan-out**: 7.7% of pincodes map to 2+ districts. Always deduplicate to `FIRST(district)` per pincode and expose `geo_confidence`.
8. **`unique_id` is NOT unique** — 11 dupes. Treat as PK candidate, not guarantee.
9. **`cluster_size` does not exist** — only `cluster_id`. Derive size with a CTE: `SELECT cluster_id, COUNT(*) FROM facilities GROUP BY cluster_id`. 99% of facilities are singletons; cluster signal is weak.
10. **Anomalous data**: large hospitals (1,391-bed Medanta) report `numberDoctors=1` — pipeline default, not real. Surface via `consistency_flag`.

Full analysis: `docs/context/data-analysis.md`. EDA conclusions: `docs/adr/001-data-uniqueness-investigation.md`.

---

## System Components & Contracts

The system is decomposed into seven independently-buildable components. See `app/DESIGN_DOC.md` for the full design and `docs/team-plan.md` for the build timeline.

| # | Component | Owner | Inputs | Outputs / Contract | Available |
|---|---|---|---|---|---|
| C1 | Source data (read-only) | — | UC catalog | `databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.{facilities, india_post_pincode_directory, nfhs_5_district_health_indicators}` | now |
| C2 | Silver `facilities_enriched` | Data Engineer (DLT) or DS2 | C1 | `workspace.facilitylens.facilities_enriched` (cols: original 49 + `district`, `statename`, `geo_ambiguity`, `geo_confidence ∈ {matched,ambiguous,unmatched}`) | +1.5h |
| C3 | Gold `trust_scores` | DS1 | C1, C2 | `workspace.facilitylens.trust_scores` — see schema below | +2.5h |
| C4 | Gold `district_desert_scores` | DS2 | C1, C2, C3 | `workspace.facilitylens.district_desert_scores` — see schema below | +2.5h |
| C5 | Gold `data_quality_report` | DS1/DS2 | C1 | `workspace.facilitylens.data_quality_report` — column-level audit (~7–10 rows) | +2.5h |
| C6 | AI services | DS1 (VS+MAS), DS2 (Genie), DE (AIBI) | C2, C3, C4 | VS index + MAS REST endpoint + Genie Space + AIBI dashboard. Env vars below. | VS +2h, MAS +2.5h |
| C7 | Dash app | App Developer | C2–C6 (via Lakebase + REST) | 7-route Dash app. Writes only to `user_reviews`. | scaffold +1h, full +5h |
| C8 | DAB / deployment | Data Engineer | All | `databricks.yml` + Lakebase sync mappings | +30m |

### C3 — `trust_scores` schema

```sql
CREATE TABLE workspace.facilitylens.trust_scores (
  facility_id              STRING NOT NULL,
  overall_score            DOUBLE,        -- 0–100
  source_count_score       DOUBLE,        -- 0–1
  domain_diversity_score   DOUBLE,        -- 0–1, distinct domains in source_urls / 15, capped
  completeness_score       DOUBLE,
  digital_activity_score   DOUBLE,
  claim_specificity_score  DOUBLE,        -- ai_classify mapped to 0.2/0.5/0.8/1.0
  text_quality_score       DOUBLE,        -- non-empty arrays + non-boilerplate
  cluster_score            DOUBLE,        -- weight 0.05 or drop (99% singletons)
  consistency_flag         BOOLEAN,
  n_sources                INT,
  n_distinct_domains       INT,
  n_fields_populated       INT,
  evidence_summary         STRING,
  last_computed            TIMESTAMP
);
```

### Trust score formula (single source of truth)

```
overall_score = 100 * GREATEST(0,
    0.25 * domain_diversity_score
  + 0.20 * completeness_score
  + 0.20 * claim_specificity_score
  + 0.15 * digital_activity_score
  + 0.10 * source_count_score
  + 0.05 * text_quality_score
  + 0.05 * cluster_score
  - (0.15 IF consistency_flag ELSE 0)
)
```

`evidence_summary`: `'Sources: {n_sources} | Domains: {n_distinct_domains} | Fields: {n_fields_populated}/5' + (' | ⚠ Capacity/doctor mismatch' if consistency_flag else '')`

### C4 — `district_desert_scores` schema

```sql
CREATE TABLE workspace.facilitylens.district_desert_scores (
  district_name         STRING,
  state_ut              STRING,
  facility_count        INT,
  avg_trust_score       DOUBLE,
  health_burden_index   DOUBLE,    -- 0–1, NFHS-5 DOUBLE cols only
  facility_supply_index DOUBLE,    -- min(count/20, 1.0)
  desert_score          DOUBLE,    -- burden − supply, range −1..+1
  desert_tier           STRING     -- 'Confirmed Desert' | 'Likely Desert' | 'Data Gap' | 'Adequate'
);
```

Tier rules (from ADR-003): Confirmed Desert = facilities exist but avg trust < 40 + high burden; Likely Desert = 0–2 facilities + high burden; Data Gap = 0 facilities, any burden; Adequate = otherwise.

### C5 — `data_quality_report` schema

```sql
CREATE TABLE workspace.facilitylens.data_quality_report (
  column_name        STRING,
  total_rows         INT,
  sql_null_count     INT,
  string_null_count  INT,
  true_missing_count INT,
  true_missing_pct   DOUBLE,
  consistency_issues INT,
  recommendation     STRING
);
```

### C6 — AI service contracts

| Service | Output | Env vars |
|---|---|---|
| Vector Search | Index `workspace.facilitylens.facilitylens_facility_index` (delta_sync on `facility_index_source`, embedding `databricks-gte-large-en` over `CONCAT_WS(' ', capability, procedure, equipment, description)`, PK `unique_id`) | `VS_ENDPOINT_URL`, `VS_INDEX_NAME`, `DATABRICKS_TOKEN` |
| MAS Supervisor | REST endpoint `mas-ec9865c6-endpoint`. Request: `{"input":[{"role":"user","content":"<NL>"}]}`. Sub-agents: `trust_agent`, `referral_agent`, `desert_agent`, `data_readiness_agent` — routed by the supervisor. | `MAS_ENDPOINT_URL`, `DATABRICKS_TOKEN` |
| Genie Space | iframe URL | `GENIE_SPACE_ID`, `DATABRICKS_HOST` |
| AI/BI Dashboard | iframe/URL | `AIBI_DASHBOARD_URL` |

App fallback: if `MAS_ENDPOINT_URL` is unset or returns error, `agents.referral_query` calls VS directly.

### C7 — App schema (writes)

```sql
-- UC Delta table in workspace.facilitylens — accessed via SQL Warehouse, NOT Lakebase
CREATE TABLE IF NOT EXISTS workspace.facilitylens.user_reviews (
  review_id   STRING NOT NULL,
  facility_id STRING NOT NULL,
  user_id     STRING NOT NULL,
  action      STRING NOT NULL,  -- 'note'|'shortlist'|'flag'|'override'
  value       STRING,
  created_at  TIMESTAMP DEFAULT current_timestamp()
) USING DELTA;
```

### App module contract

| Module | Function | Contract |
|---|---|---|
| `app/db.py` | `query(sql, params)` | Returns `list[dict]`. Uses SQL Statements API against SQL Warehouse. 120s TTL cache. |
| `app/db.py` | `query_df(sql, params)` | Returns DataFrame |
| `app/db.py` | `execute(sql, params)` | Commits write via SQL Warehouse, clears query cache |
| `app/db.py` | `write_review(facility_id, user_id, action, value)` | INSERT into `workspace.facilitylens.user_reviews` with duplicate check |
| `app/db.py` | `current_user(request)` | Reads `X-Forwarded-Email` header; falls back to `DEV_USER_ID` env var |
| `app/agents.py` | `referral_query(query_text, state=None)` | Returns `{"results": [...], "source": "mas"\|"vector_search_fallback"\|"sql_keyword_fallback"}`. Each result: `{unique_id, name, address_city, address_state, overall_score, n_sources, geo_confidence, capability, match_reason}` |
| `app/agents.py` | `trust_query(facility_id)` | Returns `{"narrative":str, "row":dict\|None}` or `{"error":..., "fallback":True}` |
| `app/agents.py` | `desert_query(district, state)` | Returns `{"narrative":str, "row":dict\|None}` or `{"error":..., "fallback":True}` |
| `components/uncertainty_badge.py` | `make_badge(score, n_sources, geo_confidence, n_fields_populated)` | Returns `html.Span` with badge + tooltip |
| `components/facility_card.py` | `render(facility, trust=None)` | Returns `dbc.Card` with cited-evidence accordion |
| `components/genie_widget.py` | `render()` | Returns `html.Iframe` for Genie Space embed, or placeholder if `GENIE_SPACE_ID` unset |

### Routes

`/` Trust Board · `/map` Map View · `/desert` Desert Analysis · `/referral` Referral Copilot · `/data-readiness` Data Readiness · `/my-work` My Work · `/facility/<id>` Facility Detail

### Uncertainty badge rules

| Badge | Condition |
|---|---|
| Green (High Trust) | `score >= 70 AND n_sources >= 2 AND geo_confidence = 'matched'` |
| Amber (Medium) | `score 40–69` OR `geo_confidence = 'ambiguous'` OR `n_sources = 1` |
| Red (Low Trust) | `score < 40` OR `n_sources = 0` OR `geo_confidence = 'unmatched'` |

Tooltip: `"Score: {score}/100 | {n_fields_populated}/5 fields | {n_sources} sources | Geo: {geo_confidence}"`

### App env contract

Env vars set in `app/app.yaml` (current state):

| Var | Set? | Purpose |
|---|---|---|
| `WAREHOUSE_ID` | ✓ | SQL Warehouse for all data reads/writes |
| `DATABRICKS_HOST` | ✓ | Workspace URL |
| `MAS_ENDPOINT_URL` | ✓ | MAS supervisor invocations URL |
| `VS_ENDPOINT_URL` | ✓ | Vector Search endpoint URL |
| `VS_INDEX_NAME` | ✓ | VS index full name |
| `PGSCHEMA` | ✓ | UC schema (`facilitylens`) |
| `DATABRICKS_TOKEN` | via binding | Workspace PAT/OAuth — covers both MAS and VS |
| `GENIE_SPACE_ID` | **missing** | Genie tab shows placeholder until set |
| `AIBI_DASHBOARD_URL` | not set | AIBI embed not configured |

`PG*` (PGHOST, PGDATABASE, PGUSER, PGPASSWORD, PGPORT) are NOT used — the app connects via SQL Warehouse, not Lakebase psycopg2.

---

## Team Roles

| Person | Owns components |
|---|---|
| Data Engineer | C2 (DLT or view), C8 (DAB + Lakebase sync), AIBI dashboard |
| DS1 | C3 (`trust_scores`), C5 (`data_quality_report`), C6 (Vector Search + MAS + KA) |
| DS2 | C2 enrichment (geo + NFHS join), C4 (`district_desert_scores`), C6 (Genie Space + Metric Views) |
| App Developer | C7 (full Dash app, all routes, callbacks, user persistence) |

---

## Core Requirements (judges' rubric)

1. Run as a Databricks App on Free Edition.
2. Use the provided facility dataset.
3. Support a clear non-technical user workflow.
4. **Cite the underlying facility text** for every claim, score, or ranking — judges check this.
5. **Communicate uncertainty** — never present weak evidence as fact.
6. **Persist user actions** — notes, shortlists, flags, overrides, review decisions.

---

## Working Style

- **ADR for big decisions**: when scope is non-trivial, write an ADR in `docs/adr/` (context, decision, consequences) before implementing.
- **Use subagents**: parallelize independent research/build tasks across subagents rather than serializing.
- **One canonical version**: if you change a contract here (schema, formula, env var), update every doc/code site referenced in the table above. Drift kills hackathons.

---

## Code Conventions

- **Null handling**: always guard `col != 'null' AND TRIM(col) != '' AND col IS NOT NULL` in UC SQL.
- **Parameterized queries only** — never string-interpolate values into SQL.
- **Never infer null as zero** — `capacity = 'null'` ≠ `capacity = 0`.
- **Schema qualification**: SQL Warehouse queries must fully-qualify with `workspace.facilitylens.<table>`. `db.py`'s `_qualify_tables()` adds this prefix automatically for unqualified table names.
- **CLI**: always `--profile hackathon`.
- **Resource creation**: confirm catalog/schema/Lakebase names with the team before provisioning.

### Geographic join pattern

```sql
WITH pincode_dedup AS (
  SELECT CAST(pincode AS STRING) AS pincode,
         FIRST(TRIM(district))   AS district,
         FIRST(TRIM(statename))  AS statename,
         COUNT(DISTINCT TRIM(district)) AS ambiguity_count
  FROM india_post_pincode_directory
  GROUP BY pincode
)
SELECT f.*, p.district, p.statename,
       p.ambiguity_count AS geo_ambiguity,
       CASE
         WHEN p.pincode IS NULL     THEN 'unmatched'
         WHEN p.ambiguity_count > 1 THEN 'ambiguous'
         ELSE 'matched'
       END AS geo_confidence
FROM facilities f
LEFT JOIN pincode_dedup p ON f.address_zipOrPostcode = p.pincode;
```

### NFHS-5 join pattern

```sql
UPPER(TRIM(f.district)) = UPPER(TRIM(n.district_name))
-- only aggregate DOUBLE columns; STRING cols contain '*' / '(n)'
```

### Cluster size (must derive — does not exist in source)

```sql
WITH cluster_sizes AS (
  SELECT cluster_id, COUNT(*) AS cluster_size
  FROM facilities
  WHERE cluster_id IS NOT NULL AND cluster_id != 'null'
  GROUP BY cluster_id
)
```

---

## What NOT To Do

- Do NOT show a score, ranking, or recommendation without the raw source text and uncertainty badge.
- Do NOT use NFHS-5 STRING columns for aggregation.
- Do NOT join the pincode directory without deduplicating first.
- Do NOT trust `numberDoctors=1` for hospitals with `capacity > 200`.
- Do NOT reference `cluster_size` in source SQL — derive it.
- Do NOT use string interpolation in SQL.
- Do NOT create Databricks resources without team confirmation.

---

## Claude Code Skills

Key skills for this project:
- `databricks-lakebase`, `databricks-lakebase-provisioned` — Postgres setup + sync
- `databricks-apps`, `databricks-apps-python` — App deployment
- `databricks-dabs`, `databricks-bundles` — Asset Bundle (C8)
- `databricks-ai-functions` — `ai_classify`, `ai_extract`
- `databricks-vector-search` — VS endpoint + delta_sync index
- `databricks-agent-bricks` — KA + MAS supervisor
- `databricks-genie` — Genie Space
- `databricks-metric-views`, `databricks-aibi-dashboards` — analytics layer
- `databricks-pipelines`, `databricks-spark-declarative-pipelines` — DLT
- `databricks-dbsql`, `databricks-unity-catalog` — SQL + governance

Verify with: `databricks aitools version`

---

## Reference Docs

| File | Purpose |
|---|---|
| `app/DESIGN_DOC.md` | Full design (architecture, schema, decisions, demo flow) |
| `docs/team-plan.md` | Hour-by-hour build plan with SQL examples |
| `agent/DESIGN.md` | Vector Search + Agent Bricks (KA + MAS) implementation |
| `docs/adr/001-data-uniqueness-investigation.md` | EDA findings — basis for revised trust formula |
| `docs/adr/002-track1-facility-trust-desk.md` | Trust Desk design (revised formula) |
| `docs/adr/003-track2-medical-desert-planner.md` | Desert Planner design |
| `docs/adr/004-track3-referral-copilot.md` | Referral Copilot design |
| `docs/adr/005-track4-data-readiness-desk.md` | Data Readiness design |
| `docs/context/data-analysis.md` | Full dataset exploration |
| `docs/context/hackathon-challenge.md` | Original challenge brief + speaker notes |
| `docs/workspace-setup.md` | Connect to the shared workspace |
| `docs/devhub-recipe.md` | DevHub recipe + Claude Code prompt |
