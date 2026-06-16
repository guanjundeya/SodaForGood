# Gold Design — single source of truth

**Last updated:** 2026-06-16
**Companions:** `silver-design.md` (silver foundation this reads from), `track1-plan.md` (UI + formula justification for T1), `track2-plan.md` (UI + tier rules for T2)
**Reads from:** `facilitylens_silver.facilities_enriched`, `facilitylens_silver.nfhs_district`, `facilitylens_silver.district_population`, `facilitylens_silver.specialty_taxonomy`

This is the canonical implementation reference for every gold table the app reads. Schemas, formulas, and tier rules live here. The track plans cite this doc for the *what*; they own the *why*.

---

## 1. Layer summary

```
SILVER  (facilitylens_silver.*)         ← typed, joined, tagged. See silver-design.md
GOLD    (facilitylens_gold.*)
  trust_scores             ← T1, one row per facility
  district_desert_scores   ← T2, one row per (nfhs_district, nfhs_state)
  data_quality_report      ← T4, ~9 rows (column-level audit)
  facility_index_source    ← T3, one row per facility (input to Vector Search)
LAKEBASE (database `facilitylens`, schema `public`)
  Synced from gold for the app to read at low latency.
```

Build order: T1 (`trust_scores`) before T2 (`district_desert_scores`) — T2 filters facilities by `overall_score >= 40`. T3 and T4 are independent of T1/T2 and can run in any order.

---

## 2. `trust_scores` — T1

One row per facility. Pure arithmetic over silver — no LLM, no joins. Recompute when silver rebuilds.

### 2.1 Schema

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_gold.trust_scores (
  facility_pk                STRING NOT NULL,    -- MD5(unique_id||name||zip), see silver-design §3.3
  overall_score              DOUBLE,             -- 0–100, integer-valued
  band                       STRING,             -- 'Green' | 'Amber' | 'Red'

  -- The five weighted components, 0.0–1.0 each (for the breakdown bars in the UI)
  domain_diversity_score     DOUBLE,             -- min(n_distinct_domains / 15, 1.0)
  completeness_score         DOUBLE,             -- n_fields_populated_key / 5
  text_specificity_score     DOUBLE,             -- BINARY 0.0 or 1.0
  digital_activity_score     DOUBLE,             -- avg(recency_score, social_score)
  authoritative_source_bonus DOUBLE,             -- BINARY 0.0 or 1.0

  -- Penalty (applied outside the weighted sum)
  consistency_flag           BOOLEAN,

  -- Counts shown alongside the breakdown
  n_sources                  INT,
  n_distinct_domains         INT,
  n_fields_populated_key     INT,                -- denominator 5

  evidence_summary           STRING,             -- pre-rendered for the trust board
  last_computed              TIMESTAMP
)
USING DELTA;
```

### 2.2 Formula

Five components with a hard MIN(1.0) cap on the weighted sum, then a flat 20-point consistency penalty applied outside. Then floor at 0.

```
overall_score = 100 * GREATEST(0, MIN(1.0,
    0.40 * domain_diversity_score
  + 0.25 * completeness_score
  + 0.20 * text_specificity_score
  + 0.10 * digital_activity_score
  + 0.05 * authoritative_source_bonus
)) - (20 IF consistency_flag ELSE 0)
```

Then floor at 0:
```sql
overall_score = GREATEST(0, ROUND(<expression above>))
```

**Component definitions:**
| Component | Definition | Source col(s) in silver |
|---|---|---|
| `domain_diversity_score` | `LEAST(n_distinct_domains / 15.0, 1.0)` | `n_distinct_domains` |
| `completeness_score` | `n_fields_populated_key / 5.0` | `n_fields_populated_key` |
| `text_specificity_score` | `1.0 IF description_length > 50 AND SIZE(capability_clean) > 3 AND SIZE(procedure_clean) > 2 ELSE 0.0` | `description`, `capability_clean`, `procedure_clean` |
| `recency_score` | `1.0 IF recency_of_page_update >= today − 6mo, 0.5 IF >= today − 2y, 0.0 OTHERWISE` (and `0.0` when NULL) | `recency_of_page_update` |
| `social_score` | `LEAST(distinct_social_media_presence_count / 5.0, 1.0)` (and `0.0` when NULL) | `distinct_social_media_presence_count` |
| `digital_activity_score` | `(recency_score + social_score) / 2.0` | derived |
| `authoritative_source_bonus` | `1.0 IF has_authoritative_source ELSE 0.0` | `has_authoritative_source` |
| `consistency_flag` | already in silver — `capacity >= 200 AND numberDoctors BETWEEN 1 AND 3` | `consistency_flag` |

Justification for the weights and what was dropped (`source_count_score`, `operator_bonus`, `cluster_score`, LLM `claim_specificity_score`) lives in `track1-plan.md §3`. Don't relitigate here.

### 2.3 Bands

| Badge | Range |
|---|---|
| Green (High Trust) | 70 – 100 |
| Amber (Medium)    | 40 – 69  |
| Red (Low Trust)   | 0 – 39   |

Cutpoints (70/40) are sketches — measure the score distribution after the first build and adjust by ±5 if the median isn't ≈50. Target distribution: ~30% Green / ~50% Amber / ~20% Red.

### 2.4 `evidence_summary`

Precomputed in gold; UI doesn't reformat. Keep this string short — it's the trust-board cell.

```
'Sources: ' || n_sources || ' | Domains: ' || n_distinct_domains || ' | Fields: ' || n_fields_populated_key || '/5'
|| (CASE WHEN has_authoritative_source THEN ' | gov/academic source' ELSE '' END)
|| (CASE WHEN consistency_flag THEN ' | ⚠ Capacity/doctor mismatch' ELSE '' END)
```

### 2.5 Reference build SQL

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_gold.trust_scores AS
WITH components AS (
  SELECT
    facility_pk,
    LEAST(n_distinct_domains / 15.0, 1.0)                          AS domain_diversity_score,
    n_fields_populated_key / 5.0                                   AS completeness_score,
    CASE
      WHEN COALESCE(description_length, 0) > 50
       AND SIZE(capability_clean) > 3
       AND SIZE(procedure_clean) > 2
      THEN 1.0 ELSE 0.0
    END                                                            AS text_specificity_score,
    CASE
      WHEN recency_of_page_update IS NULL THEN 0.0
      WHEN recency_of_page_update >= DATE_SUB(CURRENT_DATE, 180)  THEN 1.0
      WHEN recency_of_page_update >= DATE_SUB(CURRENT_DATE, 730)  THEN 0.5
      ELSE 0.0
    END                                                            AS recency_score,
    LEAST(COALESCE(distinct_social_media_presence_count, 0) / 5.0, 1.0)
                                                                   AS social_score,
    CASE WHEN has_authoritative_source THEN 1.0 ELSE 0.0 END        AS authoritative_source_bonus,
    consistency_flag,
    n_sources, n_distinct_domains, n_fields_populated_key,
    has_authoritative_source
  FROM workspace.facilitylens_silver.facilities_enriched
),
scored AS (
  SELECT
    facility_pk,
    domain_diversity_score, completeness_score, text_specificity_score,
    (recency_score + social_score) / 2.0                            AS digital_activity_score,
    authoritative_source_bonus, consistency_flag,
    n_sources, n_distinct_domains, n_fields_populated_key,
    has_authoritative_source,
    GREATEST(0, ROUND(
      100 * GREATEST(0, LEAST(1.0,
          0.40 * domain_diversity_score
        + 0.25 * completeness_score
        + 0.20 * text_specificity_score
        + 0.10 * (recency_score + social_score) / 2.0
        + 0.05 * authoritative_source_bonus
      )) - (CASE WHEN consistency_flag THEN 20 ELSE 0 END)
    ))                                                              AS overall_score
  FROM components
)
SELECT
  facility_pk,
  overall_score,
  CASE
    WHEN overall_score >= 70 THEN 'Green'
    WHEN overall_score >= 40 THEN 'Amber'
    ELSE 'Red'
  END                                                               AS band,
  domain_diversity_score, completeness_score, text_specificity_score,
  digital_activity_score, authoritative_source_bonus,
  consistency_flag, n_sources, n_distinct_domains, n_fields_populated_key,
  CONCAT(
    'Sources: ', n_sources, ' | Domains: ', n_distinct_domains,
    ' | Fields: ', n_fields_populated_key, '/5',
    CASE WHEN has_authoritative_source THEN ' | gov/academic source' ELSE '' END,
    CASE WHEN consistency_flag THEN ' | ⚠ Capacity/doctor mismatch' ELSE '' END
  )                                                                 AS evidence_summary,
  CURRENT_TIMESTAMP                                                  AS last_computed
FROM scored;
```

---

## 3. `district_desert_scores` — T2

One row per `(nfhs_district, nfhs_state)`. Reads `facilities_enriched` × `nfhs_district` × `district_population` × `trust_scores`. **Build T1 first.**

### 3.1 Schema

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_gold.district_desert_scores (
  nfhs_district           STRING,
  nfhs_state              STRING,
  population_2011         BIGINT,        -- from district_population; NULL if unmatched

  facility_count          INT,           -- all types, all trust
  hospital_count          INT,           -- facilityTypeId='hospital'
  hospital_count_trusted  INT,           -- AND overall_score >= 40 (depends on trust_scores)
  clinic_count            INT,           -- shown in drill-down only
  hospitals_per_100k      DOUBLE,        -- hospital_count_trusted / population_2011 * 1e5; NULL if pop unknown

  avg_trust_score         DOUBLE,        -- mean(overall_score) over hospitals
  public_hospital_share   DOUBLE,        -- operatorTypeId='public' / hospital_count

  health_burden_index     DOUBLE,        -- 0–1, see §3.2
  hospital_supply_index   DOUBLE,        -- 0–1, see §3.3
  desert_score            DOUBLE,        -- burden − supply, range −1..+1
  desert_tier             STRING,        -- see §3.4

  specialty_tags_present  ARRAY<STRING>, -- buckets with ≥1 trusted hospital
  specialty_tags_missing  ARRAY<STRING>, -- buckets in taxonomy − present

  data_gap_reason         STRING,        -- nullable: 'no facilities matched' | 'population_unknown'
  last_computed           TIMESTAMP
)
USING DELTA;
```

### 3.2 `health_burden_index`

Mean of 6 NFHS-5 DOUBLE indicators, normalized to 0–1. Higher = more burden.

```
health_burden_index = AVG(
    anaemia_pct           / 100.0,
    diabetes_pct          / 100.0,
    hypertension_pct      / 100.0,
    1.0 - (institutional_birth_pct / 100.0),    -- inverse: low = need
    fp_unmet_pct          / 100.0,
    1.0 - (cervical_screen_pct / 100.0)         -- inverse: low = gap
)
```

NULL if NFHS row missing.

### 3.3 `hospital_supply_index`

```
hospitals_per_100k    = hospital_count_trusted / population_2011 * 100000
hospital_supply_index = LEAST(hospitals_per_100k / 5.0, 1.0)
```

5 trusted hospitals per 100K population is the "adequate" anchor — a calibration knob, tune empirically. NULL if `population_2011` is NULL.

### 3.4 `desert_tier`

Categorical label that calls out evidence quality, separate from the numeric `desert_score`. Two-axis rule so judges see we didn't conflate "low supply" with "no data".

**Order matters.** The CASE evaluates top-to-bottom; the actionable Desert tiers come BEFORE the population check. Otherwise a high-burden district with missing Census 2011 (e.g. Araria, Bihar — burden 0.40, 0 trusted hospitals) would be swallowed into Data Gap. The tier rule keys off `hospital_count_trusted` (a count, always known), not `hospitals_per_100k` (NULL when pop is missing). The UI shows `—` for the per-100k cell when `population_2011 IS NULL`; `data_gap_reason = 'population_unknown'` is still set on those rows so the tooltip can explain the missing denominator.

| Order | Tier | Rule | Color |
|---:|---|---|---|
| 1 | Data Gap         | `facility_count = 0`                                                              | grey  |
| 2 | Data Gap         | `health_burden_index IS NULL`                                                     | grey  |
| 3 | Confirmed Desert | `hospital_count_trusted >= 1` AND `avg_trust_score < 40` AND `health_burden_index >= P75` | red   |
| 4 | Likely Desert    | `hospital_count_trusted BETWEEN 0 AND 2` AND `health_burden_index >= P75`         | orange|
| 5 | Data Gap         | `population_2011 IS NULL` (only reached if not high-burden)                       | grey  |
| 6 | Adequate         | otherwise                                                                          | green |

`P75` = 75th percentile of `health_burden_index` across all matched districts (national; per-state quartile is an option if national skews too urban).

`data_gap_reason` populated when tier is Data Gap, AND on actionable-tier rows where pop is missing (so the UI can surface "—" with an explanation):
- `'no facilities matched'` if `facility_count = 0`
- `'population_unknown'` if `population_2011 IS NULL` (set even when tier is Likely/Confirmed Desert)
- `'no_health_data'` if `health_burden_index IS NULL`

### 3.5 Specialty roll-up

```
specialty_tags_present = ARRAY of buckets b WHERE
    EXISTS facility f IN this district
    WHERE f.facilityTypeId='hospital' AND f.overall_score >= 40 AND b ∈ f.specialty_tags
specialty_tags_missing = (taxonomy − specialty_tags_present)
```

Read taxonomy from `facilitylens_silver.specialty_taxonomy`. Drill-down panel renders both lists.

---

## 4. `data_quality_report` — T4

One row per problem column, ordered by demo-worthiness. UNION ALL pattern over `facilities_enriched` (and `pincode_district_lookup` for the geo row).

### 4.1 Schema

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_gold.data_quality_report (
  column_name        STRING,
  total_rows         INT,
  sql_null_count     INT,
  string_null_count  INT,
  true_missing_count INT,
  true_missing_pct   DOUBLE,
  consistency_issues INT,           -- 0 unless this is the consistency_flag row
  recommendation     STRING         -- displayed verbatim in the UI
)
USING DELTA;
```

### 4.2 Rows (~9, ordered for the demo)

| # | column_name | true_missing_pct | recommendation |
|---|---|---:|---|
| 1 | `capacity` | 75% | "Use only when present. Do not infer 0." |
| 2 | `numberDoctors` | 64% (+ 68 consistency-flag rows) | "`1` is often a pipeline default for large hospitals." |
| 3 | `yearEstablished` | 52% | "Treat as digital-presence context, not primary attribute." |
| 4 | `recency_of_page_update` | 65% | "Strong freshness signal when present (85% on public, 34% private)." |
| 5 | `procedure` (phantom `[]`) | 11% | "Don't render an empty Procedures section in the UI." |
| 6 | `equipment` (phantom) | 27.7% | "Filter empty arrays before display or scoring." |
| 7 | `geo_resolution` | 90.5% matched / 5.1% ambiguous / 4.4% unmatched | "Show geo_confidence badge on every facility row." |
| 8 | `nfhs_district_attachment` | 79.6% raw, ~88% after district_name_mapping | "~12% of facilities have no NFHS health row — flag in the desert tier." |
| 9 | `junk_records` | 118 rows | "Excluded at silver. Reversible if a track wants to surface them." |

`recommendation` strings appear verbatim in the Data Readiness UI.

---

## 5. `facility_index_source` — T3

Projection of `facilities_enriched` shaped for Vector Search ingestion. Vector Search delta-syncs this table; we don't write to the index directly. T3's referral page reads VS results plus four display/ranking columns appended at the bottom of the schema (`latitude`, `longitude`, `primary_phone`, `address_line1`) — all four come from silver and serve T3 distance ranking + result-card display. See `track3-plan.md §6` for the broader context.

### 5.1 Schema

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_gold.facility_index_source (
  facility_pk         STRING NOT NULL,    -- VS primary key
  unique_id           STRING,             -- FDR pipeline ID (display only)
  name                STRING,
  facilityTypeId      STRING,
  operatorTypeId      STRING,
  address_city        STRING,
  address_stateOrRegion STRING,
  nfhs_district       STRING,
  nfhs_state          STRING,
  geo_confidence      STRING,
  specialty_tags      ARRAY<STRING>,

  -- The text that gets embedded
  embedding_text      STRING,             -- CONCAT_WS(' ', description, capability, procedure, equipment, specialties)

  -- Filter facets (for VS pre-filtering and post-rerank)
  overall_score       DOUBLE,             -- joined from trust_scores at projection time
  band                STRING,
  n_sources           INT,
  n_distinct_domains  INT,
  has_authoritative_source BOOLEAN,
  consistency_flag    BOOLEAN,

  -- T3 ranking + display columns (added 2026-06-16; non-embedded, filterable metadata)
  latitude            DOUBLE,             -- haversine input
  longitude           DOUBLE,              -- haversine input
  primary_phone       STRING,             -- COALESCE(officialPhone, phone_numbers_clean[0]); result card
  address_line1       STRING,             -- result card display

  last_computed       TIMESTAMP
)
USING DELTA
TBLPROPERTIES (delta.enableChangeDataFeed = true);     -- required for VS delta_sync
```

Out-of-India lat/lon outliers (6 rows per `bronze-eda.md`) and any NULL coords are **not** filtered at projection — they're handled at runtime in `_rank` so the gold contract stays maximally stable. See `track3-plan.md §6` for the rationale.

### 5.2 Vector Search index

| Setting | Value |
|---|---|
| Source table | `workspace.facilitylens_gold.facility_index_source` |
| Index name | `workspace.facilitylens_gold.facilitylens_facility_index` |
| Sync mode | `DELTA_SYNC` |
| Embedding model | `databricks-gte-large-en` |
| Embedding source column | `embedding_text` |
| Primary key | `facility_pk` |

`embedding_text` recipe:
```sql
CONCAT_WS(' ',
  description,
  ARRAY_JOIN(capability_clean,  ', '),
  ARRAY_JOIN(procedure_clean,   ', '),
  ARRAY_JOIN(equipment_clean,   ', '),
  ARRAY_JOIN(specialties_clean, ', ')
)
```

NULLs and empty arrays are silently skipped by `CONCAT_WS` / `ARRAY_JOIN`.

---

## 6. App read path

The app reads gold (and `facilities_enriched`) directly from the SQL Warehouse via `databricks api post /api/2.0/sql/statements` — no Lakebase / Postgres mirror. See `app/db.py` for the bare-table-name → schema rewrite and TTL cache. Vector Search is queried via REST for T3.

---

## 7. Build order (gold, solo, ~2.5 hours)

Assumes silver is built per `silver-design.md §10`.

1. `trust_scores` — 30 min. Single CTE chain over silver. No external deps.
2. `district_desert_scores` — 60 min. Joins silver × silver dims × `trust_scores`. Tier rules + specialty roll-up are the bulk.
3. `data_quality_report` — 30 min. UNION ALL of ~9 stat-row queries. Cheap.
4. `facility_index_source` — 20 min. Projection + embedding_text concat. Enable CDF.
5. Vector Search index creation — 10 min (Databricks-side, after CDF is on).

After this, the app has every gold table it needs and the only remaining UI work is in `track{1,2,3,4}-plan.md`.

---

## 8. Open questions

- **Cutpoints for trust bands (70/40)** — measure the actual distribution after step 1, adjust ±5 if median isn't ≈50.
- **`P75` burden threshold for desert tiers** — national vs. per-state. National is simpler for v1; revisit if it skews to one geography.
- **Should `facility_index_source` materialize or be a view?** Materialize. Vector Search delta_sync wants a Delta table with CDF; views don't qualify.
