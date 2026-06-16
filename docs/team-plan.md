# FacilityLens — All 4 Tracks Team Plan

**App**: FacilityLens — Trust-Scored Healthcare Facility Intelligence  
**Tracks**: All 4 (Facility Trust Desk · Medical Desert Planner · Referral Copilot · Data Readiness Desk)  
**Deadline**: Devpost submission 5 PM · Live judging 6–7:30 PM today

---

## What we're building

A single Databricks App with seven tabs, each solving one hackathon track. Every feature runs on the Databricks platform: a DAB-managed SQL job feeds curated Unity Catalog tables, the Databricks SQL Warehouse delivers reads, Vector Search powers semantic facility lookup, Agent Bricks orchestrates a multi-agent supervisor (MAS), Genie Space enables ad-hoc SQL exploration, and DABs deploy everything as one bundle.

| Track | App Tab | Core Databricks Feature |
|---|---|---|
| 1 — Facility Trust Desk | Trust Board | AI Functions + SQL Warehouse |
| 2 — Medical Desert Planner | Desert Analysis | NFHS-5 join + SQL Warehouse |
| 3 — Referral Copilot | Referral Copilot | Agent Bricks MAS + Vector Search |
| 4 — Data Readiness Desk | Data Readiness | Genie Space + SQL Warehouse quality metrics |

---

## Architecture

```
Unity Catalog (source)
  databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset
  ├─ facilities (10,088 rows)
  ├─ india_post_pincode_directory (165,627 rows)
  └─ nfhs_5_district_health_indicators (706 rows)
          │
          ▼
  DAB SQL Job (manually triggered — pipeline/silver/*.sql → pipeline/gold/*.sql)
  ├─ Silver (parallel): silver_facilities, silver_pincode_directory,
  │                     silver_nfhs_health, district_name_mapping
  └─ Gold (sequential): facilities_enriched, trust_scores,
                        district_desert_scores, data_quality_report
          │
          ▼
  Unity Catalog — workspace.facilitylens
  ├─ facilities_enriched  (Delta table)
  ├─ trust_scores         (Delta table)
  ├─ district_desert_scores (Delta table)
  ├─ data_quality_report  (Delta table)
  └─ user_reviews         (Delta table — app writes via SQL Warehouse)
          │
  ┌───────┴──────────────────────────────────────────────────┐
  │                                                          │
  ▼                                                          ▼
Vector Search Index                               Agent Bricks
facilitylens-vs-endpoint /                        MAS Supervisor (mas-ec9865c6-endpoint)
facilitylens_facility_index                       ├─ trust_agent
(capability+procedure+                            ├─ referral_agent
 equipment+description)                           ├─ desert_agent
                                                  └─ data_readiness_agent
          │
          ▼
  Databricks App (Dash) — reads SQL Warehouse, calls MAS/VS REST APIs
```

---

## Dataset

- **Catalog**: `databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset`
- **Warehouse**: `bbb24d4d4d3c9e07` (Serverless Starter Warehouse, `--profile hackathon`)

| Table | Rows | Purpose |
|---|---|---|
| `facilities` | 10,088 | Core dataset — 49 columns, all STRING except lat/lon |
| `india_post_pincode_directory` | 165,627 | Pincode → district mapping |
| `nfhs_5_district_health_indicators` | 706 | District-level health burden (NFHS-5) |

**Critical data quirks — read before writing any SQL**:
- Missing values stored as the string `"null"`, NOT SQL NULL
- True missing rates: `numberDoctors` 64%, `capacity` 75%, `yearEstablished` 52%, `recency_of_page_update` 65%
- Guard clause everywhere: `WHERE col != 'null' AND TRIM(col) != '' AND col IS NOT NULL`
- `source_ids` is comma-delimited string — count with `SIZE(SPLIT(source_ids, ','))`
- `capability`, `procedure`, `equipment` are JSON arrays stored as strings
- NFHS-5 `district_name` and `state_ut` have trailing spaces — always `TRIM()`
- NFHS-5 STRING columns contain suppressed `*` and estimated `(n)` values — only use DOUBLE-typed columns for aggregation
- Pincode directory: 94.8% match rate; 7.7% of pincodes map to >1 district — deduplicate before joining

Full analysis: `docs/data-analysis.md`

---

## App schema

```sql
CREATE SCHEMA IF NOT EXISTS workspace.facilitylens;

CREATE TABLE IF NOT EXISTS workspace.facilitylens.trust_scores (
  facility_id             STRING NOT NULL,
  overall_score           DOUBLE,
  source_count_score      DOUBLE,
  domain_diversity_score  DOUBLE,
  completeness_score      DOUBLE,
  digital_activity_score  DOUBLE,
  claim_specificity_score DOUBLE,
  text_quality_score      DOUBLE,
  cluster_score           DOUBLE,
  consistency_flag        BOOLEAN,
  n_sources               INT,
  n_distinct_domains      INT,
  n_fields_populated      INT,
  evidence_summary        STRING,
  last_computed           TIMESTAMP
);

CREATE TABLE IF NOT EXISTS workspace.facilitylens.facilities_enriched (
  unique_id      STRING,
  district       STRING,
  statename      STRING,
  geo_ambiguity  INT,
  geo_confidence STRING   -- 'matched' | 'ambiguous' | 'unmatched'
  -- plus all original facilities columns
);

CREATE TABLE IF NOT EXISTS workspace.facilitylens.district_desert_scores (
  district_name         STRING,
  state_ut              STRING,
  facility_count        INT,
  avg_trust_score       DOUBLE,
  health_burden_index   DOUBLE,
  facility_supply_index DOUBLE,
  desert_score          DOUBLE,   -- range -1..+1
  desert_tier           STRING    -- 'Confirmed Desert' | 'Likely Desert' | 'Data Gap' | 'Adequate'
);

CREATE TABLE IF NOT EXISTS workspace.facilitylens.data_quality_report (
  column_name        STRING,
  total_rows         INT,
  sql_null_count     INT,
  string_null_count  INT,
  true_missing_count INT,
  true_missing_pct   DOUBLE,
  consistency_issues INT,
  recommendation     STRING
);

CREATE TABLE IF NOT EXISTS workspace.facilitylens.user_reviews (
  review_id   STRING,
  facility_id STRING,
  user_id     STRING,
  action      STRING,   -- 'override' | 'note' | 'shortlist' | 'flag'
  value       STRING,
  created_at  TIMESTAMP
);
```

---

## Team Roles

Three lanes, four people. Each lane owns its boundary; cross-lane handoffs are via the contracts table (Data → App, AI → App) below.

| Lane | People | Owns | Folder |
|---|---|---|---|
| **Data** | Data team (×2) | Silver + gold SQL pipeline, Lakebase setup + sync, DAB scaffold, Genie Space, Metric Views, AIBI dashboard, `data_quality_report` | `pipeline/` |
| **AI** | AI dev (×1) | Vector Search endpoint + index, Agent Bricks KA, MAS supervisor (3 sub-agents), UC functions exposed to MAS | `agent/` |
| **App** | App dev (×1) | Dash app, all 7 routes, Lakebase connection, `agents.py` REST clients, user persistence | `app/` |

**Boundary rule** (from `agent/DESIGN.md`): the AI lane is a strict **consumer** of gold tables. It never writes pipeline tables, never reaches into bronze. The data lane never imports `agent/` code.

---

## DATA LANE

The pipeline already exists on disk — `pipeline/silver/*.sql` cleans each source independently, `pipeline/gold/*.sql` joins and computes business metrics. **`pipeline/README.md` is the source of truth for run order.** This section documents the per-table logic; the data team executes it via `databricks --profile hackathon sql query -f <path>` or via the DAB job.

### A. Silver layer (data team, ~30 min)

Already shipped — see `pipeline/silver/`. Four tables, no cross-deps, run in any order:

| File | Output | Cleans |
|---|---|---|
| `01_silver_facilities.sql` | `silver_facilities` | String `'null'` → SQL NULL, cast numerics, dedup, consistency flags |
| `02_silver_pincode_directory.sql` | `silver_pincode_directory` | Dedup to 1 row/pincode, normalize state names |
| `03_silver_nfhs_health.sql` | `silver_nfhs_health` | TRIM/UPPER names, drop `*`/`(n)` STRING cols, compute `health_burden_index` |
| `04_district_name_mapping.sql` | `district_name_mapping` | ~50-row lookup (Bengaluru→Bangalore, etc.) |

### B. Trust Scoring (data team, ~2 hr)

Skill: `databricks-ai-functions`

`cluster_size` does NOT exist in the source — derive it as a CTE before joining:

```sql
WITH cluster_sizes AS (
  SELECT cluster_id, COUNT(*) AS cluster_size
  FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities
  WHERE cluster_id IS NOT NULL AND cluster_id != 'null'
  GROUP BY cluster_id
)
```

Subscores (each 0.0–1.0):

```sql
-- source_count_score: raw count, demoted (aggregator-inflated)
LEAST(SIZE(SPLIT(source_ids, ',')) / 50.0, 1.0) AS source_count_score,
SIZE(SPLIT(source_ids, ',')) AS n_sources,

-- domain_diversity_score: distinct domains in source_urls (the real signal — see ADR-001)
SIZE(ARRAY_DISTINCT(
  TRANSFORM(
    FILTER(SPLIT(REGEXP_REPLACE(source_urls, '[\\[\\]"]', ''), ','), x -> x != ''),
    u -> REGEXP_EXTRACT(u, '://([^/]+)', 1)
  )
)) AS n_distinct_domains,
LEAST(n_distinct_domains / 15.0, 1.0) AS domain_diversity_score,

-- completeness_score (5 key fields)
(CASE WHEN numberDoctors NOT IN ('null','0','') AND numberDoctors IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN capacity     NOT IN ('null','0','') AND capacity     IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN yearEstablished NOT IN ('null','')  AND yearEstablished IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN latitude IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN address_zipOrPostcode NOT IN ('null','') AND address_zipOrPostcode IS NOT NULL THEN 1 ELSE 0 END
) / 5.0 AS completeness_score,

-- digital_activity_score
CASE
  WHEN recency_of_page_update NOT IN ('null','') AND recency_of_page_update IS NOT NULL
   AND CAST(NULLIF(distinct_social_media_presence_count,'null') AS INT) > 0 THEN 0.9
  WHEN recency_of_page_update NOT IN ('null','') AND recency_of_page_update IS NOT NULL THEN 0.5
  ELSE 0.1
END AS digital_activity_score,

-- text_quality_score: filter empty arrays + boilerplate
CASE
  WHEN LENGTH(COALESCE(NULLIF(description,'null'),'')) > 50
   AND procedure NOT IN ('null','[]','[""]','')
   AND capability NOT IN ('null','[]','[""]','') THEN 1.0
  WHEN LENGTH(COALESCE(NULLIF(description,'null'),'')) > 20 THEN 0.5
  ELSE 0.1
END AS text_quality_score,

-- cluster_score (5% weight; 99% singletons)
CASE
  WHEN cs.cluster_size > 10 THEN 1.0
  WHEN cs.cluster_size > 1  THEN 0.5
  ELSE 0.0
END AS cluster_score,

-- consistency_flag
CASE
  WHEN CAST(NULLIF(capacity,'null') AS INT) > 200
   AND CAST(NULLIF(numberDoctors,'null') AS INT) BETWEEN 1 AND 3 THEN TRUE
  ELSE FALSE
END AS consistency_flag
```

**AI function for claim specificity** (test 100 rows first):
```sql
SELECT unique_id,
  ai_classify(
    CONCAT(
      'capability: ', COALESCE(NULLIF(capability,'null'),''),
      ' procedure: ', COALESCE(NULLIF(procedure,'null'),'')
    ),
    ARRAY('general_only','basic_specialty','advanced_specialty','surgical_center')
  ) AS claim_tier
FROM facilities LIMIT 100
-- Map: general_only=0.2, basic_specialty=0.5, advanced_specialty=0.8, surgical_center=1.0
```

**Final weighted score** (canonical — single source of truth):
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
Stored as DOUBLE 0–100 (no rounding — UI rounds at display). Write to `workspace.facilitylens.trust_scores`.

Evidence summary: `CONCAT('Sources: ', n_sources, ' | Domains: ', n_distinct_domains, ' | Fields: ', n_fields_populated, '/5', CASE WHEN consistency_flag THEN ' | ⚠ Capacity/doctor mismatch' ELSE '' END)`

### C. Geographic Join & Desert Scores (data team, ~2 hr)

```sql
-- Step 1: deduplicated pincode lookup
CREATE OR REPLACE VIEW workspace.facilitylens.pincode_district_map AS
SELECT
  CAST(pincode AS STRING) AS pincode,
  FIRST(TRIM(district))   AS district,
  FIRST(TRIM(statename))  AS statename,
  COUNT(DISTINCT district) AS ambiguity_count
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.india_post_pincode_directory
GROUP BY pincode;

-- Step 2: facilities enriched with district + geo_confidence
CREATE OR REPLACE VIEW workspace.facilitylens.facilities_enriched AS
SELECT
  f.*,
  TRIM(p.district)  AS district,
  TRIM(p.statename) AS statename,
  p.ambiguity_count AS geo_ambiguity,
  CASE
    WHEN p.pincode IS NULL     THEN 'unmatched'
    WHEN p.ambiguity_count > 1 THEN 'ambiguous'
    ELSE 'matched'
  END AS geo_confidence
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities f
LEFT JOIN workspace.facilitylens.pincode_district_map p
  ON f.address_zipOrPostcode = p.pincode;

-- Step 3: district desert scores (DOUBLE NFHS columns only)
INSERT OVERWRITE workspace.facilitylens.district_desert_scores
WITH district_facilities AS (
  SELECT
    UPPER(TRIM(district)) AS district_key,
    district,
    statename,
    COUNT(*)              AS facility_count,
    AVG(ts.overall_score) AS avg_trust_score
  FROM workspace.facilitylens.facilities_enriched fe
  LEFT JOIN workspace.facilitylens.trust_scores ts ON fe.unique_id = ts.facility_id
  WHERE geo_confidence != 'unmatched'
  GROUP BY UPPER(TRIM(district)), district, statename
),
nfhs AS (
  SELECT
    UPPER(TRIM(district_name)) AS district_key,
    TRIM(district_name)        AS district_name,
    TRIM(state_ut)             AS state_ut,
    (COALESCE(all_w15_49_who_are_anaemic_pct, 0) / 100.0
     + COALESCE(w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct, 0) / 100.0
     + COALESCE(w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct, 0) / 100.0
    ) / 3.0 AS health_burden_index
  FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.nfhs_5_district_health_indicators
  WHERE all_w15_49_who_are_anaemic_pct IS NOT NULL
)
SELECT
  n.district_name,
  n.state_ut,
  COALESCE(df.facility_count, 0)  AS facility_count,
  COALESCE(df.avg_trust_score, 0) AS avg_trust_score,
  n.health_burden_index,
  LEAST(COALESCE(df.facility_count, 0) / 20.0, 1.0) AS facility_supply_index,
  n.health_burden_index - LEAST(COALESCE(df.facility_count, 0) / 20.0, 1.0) AS desert_score
FROM nfhs n
LEFT JOIN district_facilities df ON n.district_key = df.district_key;
```

### D. Data Quality Report (data team, ~1 hr — enables Track 4)

One row per key column:
```sql
INSERT INTO workspace.facilitylens.data_quality_report
SELECT
  'numberDoctors' AS column_name,
  COUNT(*) AS total_rows,
  SUM(CASE WHEN numberDoctors IS NULL THEN 1 ELSE 0 END) AS sql_null_count,
  SUM(CASE WHEN numberDoctors = 'null' THEN 1 ELSE 0 END) AS string_null_count,
  SUM(CASE WHEN numberDoctors IS NULL OR numberDoctors IN ('null','0','') THEN 1 ELSE 0 END) AS true_missing_count,
  ROUND(SUM(CASE WHEN numberDoctors IS NULL OR numberDoctors IN ('null','0','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1) AS true_missing_pct,
  SUM(CASE WHEN CAST(NULLIF(capacity,'null') AS INT) > 200 AND CAST(NULLIF(numberDoctors,'null') AS INT) BETWEEN 1 AND 3 THEN 1 ELSE 0 END) AS consistency_issues,
  'Filter: col NOT IN (''null'',''0'','''') AND col IS NOT NULL' AS recommendation
FROM facilities;
-- Repeat for: capacity, yearEstablished, recency_of_page_update, address_zipOrPostcode, latitude
```

Also compute: free-text empty-array rates for `capability`, `procedure`, `equipment`.

### E. Genie Space (data team, ~30 min)

Skill: `databricks-genie`

- Connect to `databricks_virtue_foundation_dataset_dais_2026` catalog + `workspace.facilitylens` schema
- Seed with starter questions:
  - "Which districts have the most red-badge (score < 40) facilities?"
  - "Show facilities with cardiac procedures in Maharashtra"
  - "Which states have the fewest high-trust facilities?"
  - "List facilities where capacity > 200 but numberDoctors is 1 or missing"
- Deliver Genie Space ID to App Team as `GENIE_SPACE_ID`

### F. Metric Views (data team, ~20 min)

Skill: `databricks-metric-views`

- `avg_trust_score_by_state`: AVG(overall_score) grouped by statename
- `desert_score_by_district`: district_name, state_ut, facility_count, desert_score from `district_desert_scores`
- `pct_red_badge`: % facilities with overall_score < 40

### G. AIBI Dashboard (data team, ~20 min)

Skill: `databricks-aibi-dashboards`

Panels:
1. Trust score distribution histogram (all 10,088 facilities)
2. Top 20 medical desert districts (bar chart by `desert_score`)
3. State-level avg trust score (choropleth or table)
4. Data quality matrix (column-level completeness heatmap)

Deliver dashboard URL to App Team as `AIBI_DASHBOARD_URL`.

---

## AI LANE

Strict consumer of the data lane's gold tables. Full design in `agent/DESIGN.md`. Folder: `agent/`.

### H. Vector Search Index (AI, ~30 min)

Skill: `databricks-vector-search`

- Source: a CDF-enabled projection of `facilities_enriched` (`facility_index_source`) — keeps the index decoupled from the gold table's rebuild cadence.
- Embed `CONCAT_WS(' ', capability, procedure, equipment, description)` per facility.
- Endpoint: `facilitylens-vs-endpoint`. Index: `facilitylens_facility_index`. Type: `delta_sync`. Embedding: `databricks-gte-large-en`. PK: `unique_id`.
- Deliver to App: `VS_ENDPOINT_URL`, `VS_INDEX_NAME`, `VS_TOKEN`.

### I. Knowledge Assistant + MAS Supervisor (AI, ~45 min)

Skill: `databricks-agent-bricks`

**Knowledge Assistant (KA)**: indexes `capability`, `procedure`, `equipment`, `description` per facility. Answers "what does this facility claim?" with field-level citations — used by Trust Board evidence panel.

**MAS Supervisor** — single REST endpoint, three sub-agents backed by UC functions that read gold tables:

| Sub-agent | UC function | Input | Output |
|---|---|---|---|
| `trust_agent` | `fn_trust_lookup` | `facility_id` | Trust score breakdown + evidence summary |
| `referral_agent` | `fn_referral_search` | `query`, `state?` | Top-3 facilities from VS ranked by `0.6*trust + 0.4*similarity`, Red excluded unless no alts |
| `desert_agent` | `fn_desert_lookup` | `district`, `state` | Desert score + narrative on contributing health burden factors |

Deliver to App: `MAS_ENDPOINT_URL`, `MAS_TOKEN`.

**App fallback contract**: if `MAS_ENDPOINT_URL` is unset or errors, `agents.referral_query` calls VS directly. The AI lane is responsible for keeping the fallback path's response shape identical to MAS's.

---

## CONTRACTS: Data → App, AI → App

| From | Resource | How consumed | Env var |
|---|---|---|---|
| Data | SQL Warehouse (gold tables in UC) | Databricks SQL Statements API (`db.py`) | `WAREHOUSE_ID`, `DATABRICKS_HOST` |
| Data | `workspace.facilitylens.*` tables | SQL SELECT via `db.py` | tables: `trust_scores`, `facilities_enriched`, `district_desert_scores`, `data_quality_report`, `user_reviews` |
| Data | Genie Space | iframe embed | `GENIE_SPACE_ID` (not yet set in app.yaml) |
| AI | Vector Search | REST API | `VS_ENDPOINT_URL`, `VS_INDEX_NAME` |
| AI | MAS endpoint | REST API (`agents.py`) | `MAS_ENDPOINT_URL`, `DATABRICKS_TOKEN` |

---

## APP TEAM

### File structure

```
app/
  app.py                   # Dash entry point, OAuth, env config
  db.py                    # Lakebase psycopg2 helpers
  agents.py                # MAS REST client, VS REST client
  pages/
    trust_board.py         # Track 1: searchable/filterable facility list
    map_view.py            # Track 1+2: Plotly scatter_mapbox
    desert.py              # Track 2: medical desert bar chart + table
    referral.py            # Track 3: Referral Copilot (MAS chat widget)
    data_readiness.py      # Track 4: data quality table + Genie embed
    my_work.py             # User notes / shortlists / flags
  components/
    facility_card.py       # Reusable detail panel with raw evidence text
    uncertainty_badge.py   # Green / Amber / Red badge + tooltip
    genie_widget.py        # iframe embed wrapper
requirements.txt
databricks.yml
```

### db.py (SQL Warehouse connection)

All app reads and writes go through the Databricks SQL Statements API against `workspace.facilitylens.*` tables. No Lakebase/psycopg2 dependency.

```python
# Actual implementation pattern (see app/db.py for full source)
from databricks.sdk import WorkspaceClient

def query(sql, params=None):
    """Returns list[dict]. Results cached 120s in-process."""
    ...  # POSTs to /api/2.0/sql/statements, polls until SUCCEEDED

def execute(sql, params=None):
    """Commits write and clears query cache."""
    ...

def write_review(facility_id, user_id, action, value):
    """INSERT into workspace.facilitylens.user_reviews with duplicate check."""
    ...
```

Always use `%s` parameterized placeholders — never string interpolation in SQL. Table references are auto-qualified to `workspace.facilitylens.<table>` by `_qualify_tables()`.

### agents.py (MAS + VS clients)

The supervisor is router-shaped (NL prompt in, NL/structured data out) — not RPC-shaped. The app sends one NL prompt and the supervisor picks the right sub-agent.

```python
# Actual implementation pattern (see app/agents.py for full source)

def _call_mas(prompt: str) -> dict:
    """POST NL prompt; returns {"error":..., "fallback":True} on failure."""
    resp = requests.post(
        os.getenv("MAS_ENDPOINT_URL"),
        headers={"Authorization": f"Bearer {_token()}"},
        json={"input": [{"role": "user", "content": prompt}]},  # OpenAI Responses schema
        timeout=90,
    )
    ...

def referral_query(query_text, state=None) -> dict:
    """MAS → VS fallback → SQL keyword fallback. Returns {"results": [...], "source": ...}"""
    ...
```

Token: `DATABRICKS_TOKEN` (one token covers both MAS and VS — there is no separate `VS_TOKEN`).

### Build order

**Hour 0–1** (unblocked — no Lakebase needed yet):
- Scaffold `app.py`, `db.py` stub, all page modules, `uncertainty_badge` component
- Wire 5-tab Dash layout with placeholder content

**Hour 1–3** (Lakebase live per contract):
- **Trust Board** (Track 1): paginated facility list, trust badge, state/tier/text filters, Facility Card with evidence panel and raw text citations, user action buttons (note/shortlist/flag)
- **Map View** (Track 1+2): `plotly.express.scatter_mapbox`, color=trust tier, size∝capacity, click→Facility Card, `open-street-map` style

**Hour 3–4** (MAS + VS live):
- **Referral Copilot** (Track 3): text input + state selector → `referral_query()` → ranked result cards with trust badges and match rationale
- Fallback to direct VS call if MAS not ready

**Hour 4–5** (Genie Space + `data_quality_report` live):
- **Desert Analysis** (Track 2): bar chart top-20 districts by `desert_score`, table with health burden breakdown, click district → filter Trust Board
- **Data Readiness Desk** (Track 4): `data_quality_report` table (≥80% green, 50–79% amber, <50% red), Genie Space iframe embed, "Export flagged records" CSV download

**Hour 5–6**:
- **My Work** tab: current user's notes/shortlists/flags with inline delete/edit
- Integration test end-to-end, regression check
- Demo rehearsal

### Uncertainty badge rules

| Badge | Condition |
|---|---|
| Green | `score ≥ 70 AND n_sources ≥ 2 AND geo_confidence = 'matched'` |
| Amber | `score 40–69 OR geo_confidence = 'ambiguous' OR n_sources = 1` |
| Red | `score < 40 OR n_sources = 0 OR geo_confidence = 'unmatched'` |

Tooltip: `"Based on {n}/5 fields populated, {s} sources, geo: {geo_confidence}"`

### User persistence

```python
from uuid import uuid4

def write_review(conn, facility_id, user_id, action, value):
    conn.execute(
        "INSERT INTO workspace.facilitylens.user_reviews VALUES (%s,%s,%s,%s,%s,current_timestamp())",
        (str(uuid4()), facility_id, user_id, action, value)
    )
```

Actions: `'note'`, `'shortlist'`, `'flag'`, `'override'`

---

## DAB Scaffold

Skill: `databricks-dabs`

Owned by the data lane. `databricks.yml` wires:
- SQL Warehouse: `bbb24d4d4d3c9e07` (`--profile hackathon`)
- A SQL pipeline **job** (not DLT) that runs `pipeline/silver/*.sql` then `pipeline/gold/*.sql` in the order documented in `pipeline/README.md` — 8 tasks total (4 silver parallel, 4 gold sequential)
- VS endpoint + index resources (referenced from `agent/`)
- MAS supervisor resources (referenced from `agent/`)
- App deployment target (`app/`) with `app.yaml` env bindings: `WAREHOUSE_ID`, `DATABRICKS_HOST`, `MAS_ENDPOINT_URL`, `DATABRICKS_TOKEN`, `VS_ENDPOINT_URL`, `VS_INDEX_NAME`, `PGSCHEMA`
- Note: `GENIE_SPACE_ID` is not yet configured in `app.yaml` — Genie tab shows a placeholder until set

---

## Team Milestones

Anchored on ADR-007 tiers. Each tier is independently demoable — fall back to the previous tier if a later one slips.

### Tier 1 — Unblock app (target: +1.5 hr)

| Lane | Deliverable | Unblocks |
|---|---|---|
| Data | `facilities_enriched` (10,088 rows, pincode join, no NFHS) | All app routes (base table) |
| Data | `trust_scores` (10,088 rows; `claim_specificity_score=0.5` if `ai_classify` unavailable) | Trust Board, Map, Facility Detail, Referral stub |
| Data | `workspace.facilitylens.user_reviews` Delta table created in UC | My Work, all user actions |
| App | Scaffold + 7-route layout + `db.py` working against SQL Warehouse | Tier 2 visual work |

**Gate**: app dev confirms Trust Board renders 10K rows with uncertainty badges.

### Tier 2 — All routes functional (target: +2.5 hr)

| Lane | Deliverable | Unblocks |
|---|---|---|
| Data | `district_desert_scores` (≥500 rows, all 4 tiers represented) | Desert Analysis route |
| Data | `data_quality_report` (7+ rows; `numberDoctors` ≈ 64% missing) | Data Readiness route |
| Data | Genie Space created + schema grants | Data Readiness embed |
| Data | AIBI dashboard published | App header embed |
| App | Trust Board + Map + Desert + Data Readiness rendering | Tier 3 wiring |

**Gate**: every route navigates without error against real data.

### Tier 3 — AI services + demo polish (target: +4 hr)

| Lane | Deliverable | Unblocks |
|---|---|---|
| AI | `facility_index_source` (CDF projection) + VS endpoint + index ONLINE | Referral Copilot semantic path |
| AI | UC functions (`fn_trust_lookup`, `fn_referral_search`, `fn_desert_lookup`) | MAS sub-agents |
| AI | KA + MAS supervisor live, `MAS_ENDPOINT_URL` delivered | Referral, Trust evidence, Desert narrative |
| App | `agents.referral_query` wired to MAS with VS fallback path verified | Track 3 demo |
| App | User persistence working end-to-end (note/shortlist/flag/override) | Demo rehearsal |

**Gate**: VS query "cardiac surgery Rajasthan" returns semantic matches; MAS `referral_agent` returns top-3 with badges.

### Demo rehearsal (target: +5 hr)

| Lane | Deliverable |
|---|---|
| All | 3-minute end-to-end demo run, regression sweep across 7 routes |

Devpost submission **5 PM**. Live judging **6–7:30 PM**.

---

## Demo Script (3 min — all 4 tracks)

1. **(30s)** Open app. "FacilityLens — trust-scored healthcare intelligence across 10,000 Indian facilities. We're competing in all four tracks."
2. **(30s)** **Track 1**: Search "cardiac". Click Red badge → evidence panel, uncertainty tooltip. Click Green badge → source citations, raw text. "We never hide evidence."
3. **(30s)** **Track 2**: Switch to Desert Map. "This district ranks highest on our desert score — high health burden, few trusted facilities."
4. **(30s)** **Track 3**: Referral Copilot. Type "Find a facility for maternal care in Rajasthan". Show top 3 with trust badges and match rationale.
5. **(30s)** **Track 4**: Data Readiness. "47% of facilities have missing doctor counts — here's exactly what needs fixing before a planner can trust this data." Click Genie Space for ad-hoc SQL.
6. **(20s)** Save a note to a facility. Switch to My Work tab — note persists.

---

## What to avoid

- **Do not** present any score or recommendation without raw source text visible — judges look for this
- **Do not** infer `null` string as zero — treat as missing
- **Do not** use string interpolation in SQL — always parameterized queries
- **Do not** join NFHS-5 STRING columns (`*` suppressed values) — use only DOUBLE columns
- **Do not** join pincode directory without deduplicating first (fan-out risk)
- **Do not** show a score without the uncertainty badge and tooltip
