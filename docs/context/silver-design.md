# Silver Design — single source of truth

**Last updated:** 2026-06-16
**Supersedes:** `data-analysis.md` (archived), `three-table-join-investigation.md` (archived)
**Companions:** `bronze-eda.md` + `bronze-structure.md` (column-level profile this is built from), `gold-design.md` (the gold tables that read from silver)
**Read also:** `hackathon-challenge.md` (immutable brief)

This is the only doc you need to build the silver layer. Trust formula, desert tier rules, and the rest of the gold-table specs live in `gold-design.md`.

---

## 1. Canonical numbers

These are the numbers we cite in code, the demo, and the data-readiness report. Do not pull coverage stats from the archived docs — they were measured on the raw catalog before junk filtering.

| Metric | Value | Source |
|---|---:|---|
| Facilities (bronze) | 10,088 | bronze-eda |
| Junk records to exclude at silver | 118 | bronze-eda + data-analysis §3.5 |
| Facilities (silver, post-junk-filter) | 9,970 | derived |
| Pincode → district matched (single) | 90.5% | three-table-join investigation |
| Pincode ambiguous (≥2 districts) | 5.1% | three-table-join investigation |
| Pincode unmatched | 4.4% | three-table-join investigation |
| Facility → NFHS-5 health row (raw join) | 79.6% | three-table-join investigation |
| Facility → NFHS-5 (after district name mapping) | ~88–90% | projected |
| District-name mismatches (BENGALURU/Bangalore etc.) | 1,554 facilities | three-table-join investigation |
| `unique_id` duplicate keys | 11 (22 rows) | bronze-eda |
| Cluster singletons | 9,948 / 9,959 (99%) | bronze-eda |
| Out-of-India lat/lon outliers | 6 rows (lat outside 8–37 or lon outside 68–97) | bronze-eda |
| Capacity ≥ 200 with doctors ≤ 3 (consistency flag) | **68** | bronze-structure (revised from ~15) |
| `procedure` phantom (`[]` / `[""]` / etc.) | 11.0% (1,089 rows) | bronze-structure |
| `equipment` phantom (broad def: `[]`/`[""]`/`["",""]`/`[null]`) | **27.7%** (2,732 rows) | bronze-structure (revised up from 21.6%) |
| `source_ids` JSON-array shape (NOT comma-delimited) | 99.8% parse as `array<string>` | bronze-structure |
| Authoritative source presence (`gov.in`/`nic.in`/pubmed/wikipedia) | 12.4% (1,236 facilities) | bronze-structure |
| `n_distinct_domains` per facility (median / p90) | 5 / 15 | bronze-structure |

---

## 2. Layer architecture

Two schemas: `facilitylens_silver` for typed/cleaned/joinable infrastructure, `facilitylens_gold` for analytical outputs each track reads. Bronze stays read-only.

```
BRONZE (read-only)
  workspace.facilitylens_bronze.facilities                       (10,088 × 51)
  workspace.facilitylens_bronze.india_post_pincode_directory     (165,627 × 11)
  workspace.facilitylens_bronze.nfhs_5_district_health_indicators(706 × 109)

SILVER (typed, deduped, geo-resolved, taxonomy-tagged — shared)
  workspace.facilitylens_silver.pincode_district_lookup     ← one row per pincode
  workspace.facilitylens_silver.district_name_mapping       ← ~50 rows, hand-curated
  workspace.facilitylens_silver.nfhs_district               ← only DOUBLE indicators we use
  workspace.facilitylens_silver.district_population         ← Census 2011 (T2 needs)
  workspace.facilitylens_silver.specialty_taxonomy          ← 12 buckets (T2 needs)
  workspace.facilitylens_silver.pincode_centroid            ← derived lat/lon per pincode (T3 needs)
  workspace.facilitylens_silver.facilities_enriched         ← THE foundation table

GOLD (analytical — see gold-design.md for schemas, formulas, build SQL)
  workspace.facilitylens_gold.trust_scores             ← T1
  workspace.facilitylens_gold.district_desert_scores   ← T2
  workspace.facilitylens_gold.facility_index_source    ← T3 (input to Vector Search)
  workspace.facilitylens_gold.data_quality_report      ← T4
```

NFHS-5, district_population, specialty_taxonomy, pincode_centroid stay as **dimensions** — joined on demand (or loaded into app memory in pincode_centroid's case). Only `facilities_enriched` is denormalized; everything else is a small reference table.

---

## 3. `facilities_enriched` — the foundation

### 3.1 Drop list (15 columns)

Cut at silver. Every one is ≥87% missing or constant. Removing them removes 15 places to forget the `'null'` filter.

| Column | Reason | Evidence |
|---|---|---|
| `organization_type` | constant `'facility'` | bronze-eda |
| `address_country` | constant `'India'` | bronze-eda |
| `address_countryCode` | constant `'IN'` | bronze-eda |
| `countries` | 99.7% missing | bronze-eda |
| `acceptsVolunteers` | 99.6% missing | bronze-eda |
| `area` | 98.7% missing | bronze-eda |
| `affiliationTypeIds` | 87.6% missing | bronze-eda |
| `source` | 99% `'kie'` | bronze-eda |
| `content_table_id` | internal pipeline id | — |
| `source_content_id` | internal pipeline id | — |
| `cluster_id` | 99% singletons, dead signal | bronze-eda |
| `affiliated_staff_presence` | mostly `true`, no discrimination | data-analysis §11 |
| `custom_logo_presence` | mostly `true`, no discrimination | data-analysis §11 |
| `number_of_facts_about_the_organization` | 72.7% missing | bronze-eda |
| `coordinates` (JSON STRING) | redundant with lat/lon DOUBLE (99.99% agree, bronze-structure) | — |
| `websites` | mis-named — list of pages mentioning the facility, not facility-owned URLs; redundant with `source_urls` | bronze-structure |
| `post_metrics_most_recent_social_media_post_date` | `recency_of_page_update` already covers freshness | bronze-structure |
| `post_metrics_post_count` | 62.5% missing, weak signal | bronze-eda |
| `engagement_metrics_n_likes` | 22.7% missing; `n_followers` is the better correlate | bronze-eda |
| `engagement_metrics_n_engagements` | 51.5% missing | bronze-eda |

That's **20 columns** dropped. Bronze 51 → silver 31, plus ~10 derived columns. Removing them removes ~20 places to forget the `'null'` filter.

### 3.2 Keep + cast (the working set, ~30 cols)

Apply `clean_str()` to every STRING column, defined as:
```sql
CASE WHEN col IS NULL OR LOWER(TRIM(col)) IN ('null', '') THEN NULL ELSE TRIM(col) END
```

Cast numerics with `TRY_CAST` — `capacity` has 3 rows with URLs/JSON, `distinct_social_media_presence_count` has float lat/lon leakage.

```
unique_id, name, facilityTypeId, operatorTypeId,
address_line1, address_line2, address_line3, address_city, address_stateOrRegion, address_zipOrPostcode,
latitude (DOUBLE), longitude (DOUBLE),
yearEstablished (INT, range 1850–2026), numberDoctors (INT), capacity (INT),
specialties, capability, procedure, equipment, description,
phone_numbers, officialPhone, email, websites, officialWebsite, facebookLink,
source_ids,                         -- separate array<string>, not paired with URLs
source_links_clean,                 -- array<struct<url,type>>, see §3.3 derived
recency_of_page_update (DATE),
distinct_social_media_presence_count (INT),
engagement_metrics_n_followers (INT)
```

### 3.3 Derived columns (the load-bearing ones)

| Column | Definition | Used by |
|---|---|---|
| `facility_pk` | `MD5(COALESCE(unique_id,'') \|\| '\|' \|\| COALESCE(name,'') \|\| '\|' \|\| COALESCE(address_zipOrPostcode,''))` | Stable PK across silver/gold/VS index (because `unique_id` has 11 dupes) |
| `district` | from `pincode_district_lookup` | T2, T4 |
| `pincode_state` | from `pincode_district_lookup` | T2 (compare against `address_stateOrRegion`) |
| `nfhs_district` | `COALESCE(district_name_mapping.nfhs_district, district)` | T2 join key |
| `nfhs_state` | state-normalized form (see §5.2) | T2 join key |
| `geo_ambiguity` | `n_districts_for_pincode` from lookup (1 = clean, 2+ = ambiguous) | T1, T4 |
| `geo_confidence` | `'matched'` / `'ambiguous'` / `'unmatched'` | T1, T3 (badge) |
| `is_in_india_bounds` | `lat BETWEEN 8 AND 37 AND lon BETWEEN 68 AND 97` | T1, app map |
| `n_sources` | `SIZE(FROM_JSON(source_ids, 'array<string>'))` after clean — **NOT `SPLIT(',')`** (bronze-structure resolved: column is JSON-array, not CSV) | T1 |
| `n_distinct_domains` | distinct registrable domains in `source_urls`, capped at 15 | T1 (load-bearing) |
| `has_authoritative_source` | bool — `.gov.in`, `.nic.in`, `pmc.ncbi.nlm.nih.gov`, `wikipedia.org` in `source_urls` | T1 |
| `capability_clean` | parsed JSON array, `''`/`null` removed | T3, T1 |
| `procedure_clean` | parsed JSON array, `''`/`null` removed | T3, T1 |
| `equipment_clean` | parsed JSON array, `''`/`null` removed | T3, T1 |
| `source_links_clean` | `array<struct<url:string,type:string>>` — paired url+type per source. **Do NOT split into separate `source_urls_clean` and `source_types_clean` arrays:** bronze emits parallel arrays of mismatched lengths (e.g. 35 URLs / 50 types), so independent filtering desyncs them. The detail-page Sources table reads this directly. | T1 (Sources table) |
| `source_ids_clean` | parsed JSON array, `''`/`null` removed (kept separate; not aligned with URLs) | — |
| `n_fields_populated_total` | count of {name, capability, procedure, equipment, description, phone, email, website, lat, lon, year, capacity} non-empty after array-empty filter — **for junk filtering, denominator 12** | silver junk filter |
| `n_fields_populated_key` | count of {name, capability, procedure, equipment, description} non-empty — **for trust scoring, denominator 5** | T1 |
| `consistency_flag` | `capacity >= 200 AND numberDoctors BETWEEN 1 AND 3` | T1 |
| `is_junk_record` | `n_fields_populated_total < 7 OR name IS NULL OR name LIKE '[%'` | filter at silver |
| `specialty_tags` | `array<string>` of buckets matched against `silver_specialty_taxonomy` patterns over UNION of `specialties_clean ∪ capability_clean ∪ procedure_clean ∪ equipment_clean` | T2 (district roll-up), T3 (faceted recall) |

**Two distinct field-population counts.** Easy to confuse. Always use the suffixed names (`_total` for filtering, `_key` for scoring). Never reference a bare `n_fields_populated`.

### 3.4 Junk filter — exclude at silver

```sql
WHERE NOT (n_fields_populated_total < 7 OR name IS NULL OR name LIKE '[%')
```

Drops ~118 scraping-artifact rows. Reversible — if a track later wants to surface "data we excluded," we can flip this to a flag instead.

---

## 4. `pincode_district_lookup` — the join bridge

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.pincode_district_lookup AS
SELECT
  CAST(pincode AS STRING)              AS pincode,
  FIRST(TRIM(district))                AS district,
  FIRST(TRIM(statename))               AS pincode_state,
  COUNT(DISTINCT TRIM(district))       AS n_districts_for_pincode,
  COLLECT_SET(TRIM(district))          AS all_districts_for_transparency
FROM workspace.facilitylens_bronze.india_post_pincode_directory
WHERE pincode IS NOT NULL
GROUP BY CAST(pincode AS STRING);
```

Drop from source: `officename`, `officetype`, `delivery`, `circlename`, `regionname`, `divisionname`, `latitude`, `longitude`. None feed downstream.

---

## 5. District + state name normalization

The single highest-leverage fix in this whole pipeline. Recovers ~1,200 facilities for T2 desert scoring.

### 5.1 `district_name_mapping` — ~50 rows, hand-curated

The pincode directory and NFHS-5 use different district names. Three categories of mismatch:

**Renamed (post-NFHS-5 survey):**
| Pincode-dir name | NFHS-5 name | Facilities recovered |
|---|---|---:|
| BENGALURU URBAN | Bangalore | 287 |
| GURUGRAM | Gurgaon | 140 |
| PRAYAGRAJ | Allahabad | 56 |

**Spelling/format:**
| Pincode-dir name | NFHS-5 name | Facilities recovered |
|---|---|---:|
| MEDCHAL MALKAJGIRI | Medchal-Malkajgiri | 96 |
| VISAKHAPATANAM | Visakhapatnam | 52 |
| DARJEELING | Darjiling | 42 |
| HOWRAH | Haora | 26 |
| PASCHIM BARDHAMAN | Paschim Barddhaman | 26 |

**Structural:**
| Pincode-dir name | NFHS-5 name | Facilities recovered |
|---|---|---:|
| 24 PARAGANAS NORTH | North Twenty Four Pargana | 70 |

**No NFHS data exists** (district created post-2021, leave unmatched, surface as "no health survey data"):
NTR (AP), KAMRUP METRO (AS), S.A.S Nagar (PB), and ~10 others — total ~350 facilities.

Materialize as:
```sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.district_name_mapping (
  pincode_dir_district  STRING,    -- UPPER(TRIM(...))
  nfhs_district         STRING,    -- exact match to NFHS district_name (post-TRIM)
  reason                STRING     -- 'renamed' | 'spelling' | 'structural'
);
```

### 5.2 State normalization (5 rows, inline CASE)

```sql
CASE UPPER(TRIM(pincode_state))
  WHEN 'MAHARASHTRA'                           THEN 'MAHARASTRA'                          -- NFHS typo
  WHEN 'DELHI'                                 THEN 'NCT OF DELHI'
  WHEN 'JAMMU AND KASHMIR'                     THEN 'JAMMU & KASHMIR'
  WHEN 'ANDAMAN AND NICOBAR ISLANDS'           THEN 'ANDAMAN & NICOBAR ISLANDS'
  WHEN 'THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU' THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
  ELSE UPPER(TRIM(pincode_state))
END
```

State must be in the NFHS join condition — without it, facilities in "Aurangabad, Maharashtra" join to BOTH the Bihar and Maharashtra NFHS rows (8 districts have name collisions across states → 86 fan-out rows).

---

## 6. `nfhs_district` — slim from 109 → 12 cols

Keep only DOUBLE indicators we score against. STRING indicator columns hide `*` (suppressed) and `(n)` (estimated) values — drop them so no one forgets the filter.

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.nfhs_district AS
SELECT
  TRIM(district_name)                                                   AS district_name,
  TRIM(state_ut)                                                        AS state_ut,
  households_surveyed                                                   AS sample_size,
  -- Health burden (T2 burden index)
  all_w15_49_who_are_anaemic_pct                                        AS anaemia_pct,
  w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct       AS diabetes_pct,
  w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct       AS hypertension_pct,
  -- Maternal (inverse: low = need)
  institutional_birth_5y_pct                                            AS institutional_birth_pct,
  fp_unmet_total_cm_w15_49_7_pct                                        AS fp_unmet_pct,
  -- Cancer screening gap (inverse: low = gap)
  women_age_30_49_years_ever_undergone_a_cervical_screen_pct            AS cervical_screen_pct,
  -- Context
  hh_member_covered_health_insurance_pct                                AS health_insurance_pct,
  women_age_15_49_who_are_literate_pct                                  AS women_literacy_pct
FROM workspace.facilitylens_bronze.nfhs_5_district_health_indicators;
```

Trade: if a track later needs pediatric vaccinations or other NFHS metrics, extend silver. Reversible.

---

## 6.1 `district_population` — Census 2011 reference (T2 only)

T2's `hospitals_per_100k` needs a population denominator. India hasn't run a national census since 2011 (the 2021 cycle is delayed; no district-level data released as of 2026-06). Census 2011 is the only ground-truth district population we have — used for **rank-order comparisons**, not absolute claims. UI must surface the year as a tooltip.

**Source.** `docs/census2011.csv` in this repo (609 of 640 districts, 95% coverage; the 30 missing rows are at ranks 121–150 in the mid-population range — a quirk of this mirror, not the Foundation's target deserts). Upload to `/Volumes/workspace/facilitylens_bronze/reference/census2011.csv` before building the table.

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.district_population AS
SELECT
  TRIM(State)                                                      AS state,
  TRIM(District)                                                   AS district,
  CAST(REPLACE(Population, ',', '') AS BIGINT)                     AS population_2011,
  TRY_CAST(REGEXP_EXTRACT(Growth, '(-?[0-9.]+)', 1) AS DOUBLE)     AS growth_2001_2011_pct,
  TRY_CAST(`Sex-Ratio` AS INT)                                     AS sex_ratio,
  TRY_CAST(Literacy AS DOUBLE)                                     AS literacy_pct
FROM read_files('/Volumes/workspace/facilitylens_bronze/reference/census2011.csv',
                format => 'csv', header => true);
```

District names won't perfectly match NFHS / pincode names. T2 join uses the same `district_name_mapping` bridge as NFHS — extend §5.1 if the residue is meaningful (~30–50 manual rows budgeted at 30 min). Districts not in this file get `population_2011 = NULL` and surface in T2 as `desert_tier = 'Data Gap'` (with `data_gap_reason = 'population_unknown'`) unless burden is top-quartile.

---

## 6.2 `specialty_taxonomy` — 12 buckets for keyword tagging (T2 + T3)

Free-text specialty info is scattered across `specialties`, `capability`, `procedure`, `equipment`. No clean enum. Define a fixed 12-bucket taxonomy + regex per bucket; match each facility once at silver so T2 (district roll-up) and T3 (faceted Vector Search) read the result, not re-compute it.

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.specialty_taxonomy (
  bucket          STRING,
  regex_pattern   STRING,
  notes           STRING
);

INSERT INTO workspace.facilitylens_silver.specialty_taxonomy VALUES
  ('cardiac',            'cardio|cardiac|heart|cath\\b|angio|coronary',                  NULL),
  ('oncology',           'oncolog|cancer|chemo|radiothera|tumou?r',                      NULL),
  ('maternal',           'matern|obstet|gynec|gynaec|labour|delivery|midwif',            NULL),
  ('orthopedic',         'orthop|joint replacement|spine|fracture|arthroscop',           NULL),
  ('dental',             'dental|dentist|endodont|orthodont|periodont',                  NULL),
  ('ophthalmology',      'ophthalm|eye|cataract|retina|lasik',                           NULL),
  ('general_surgery',    'general surger|laparoscop|hernia|appendect|cholecyst',         NULL),
  ('emergency',          'emergenc|trauma|24/?7|critical care|icu\\b',                   NULL),
  ('diagnostic_imaging', 'mri\\b|ct scan|x.?ray|ultrasound|sonograph|radiolog',          NULL),
  ('dialysis',           'dialys|nephrolog|kidney',                                      NULL),
  ('neurology',          'neurolog|neurosurg|stroke|epilep',                             NULL),
  ('pediatric',          'p[ae]diatric|neonat|child health|nicu',                        NULL);
```

Tagging in `facilities_enriched` (see §7):
```sql
ARRAY_DISTINCT(FILTER(
  TRANSFORM(
    (SELECT COLLECT_LIST(t.bucket) FROM specialty_taxonomy t
     WHERE EXISTS(
       CONCAT(specialties_clean, capability_clean, procedure_clean, equipment_clean),
       x -> LOWER(x) RLIKE t.regex_pattern
     )),
    b -> b
  ),
  b -> b IS NOT NULL
))
```

(In practice we pre-broadcast the 12 patterns into the silver query as `CASE WHEN EXISTS(... RLIKE 'cardio|cardiac|...') THEN 'cardiac' END`-style expressions, then `ARRAY_DISTINCT(ARRAY_REMOVE(ARRAY(...), NULL))`. Cleaner than a correlated subquery.)

**Why not `ai_classify`.** Cost, latency, taxonomy drift, and unnecessary — these arrays already use medical vocabulary. Regex captures it. Over-tagging risk (e.g., "heart" outside cardiac context) handled by spot-checking the top-10 most-tagged facilities per bucket after first run; add negative patterns if needed.

---

## 6.3 `pincode_centroid` — derived lat/lon per pincode (T3 only)

T3's "From pincode" referral flow needs to convert a 6-digit pincode → (lat, lon) so the page can rank candidates by haversine distance. **The bronze India Post pincode directory has lat/lon columns but they're junk** — 12,007 of 165,627 rows are the literal `'NA'`, parseable values include `233M` as a max, and ranges fall outside India (see §4 for why we drop those columns from `pincode_district_lookup`).

Solution: derive a centroid per pincode from the **facility cloud itself** — `AVG(latitude, longitude)` over `facilities_enriched`, restricted to in-bounds rows. Self-consistent with everything else we render. ~3,217 rows (one per pincode that has ≥1 in-bounds facility).

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.pincode_centroid AS
SELECT
  address_zipOrPostcode                AS pincode,
  AVG(latitude)                        AS lat,
  AVG(longitude)                       AS lon,
  COUNT(*)                             AS n_facilities
FROM workspace.facilitylens_silver.facilities_enriched
WHERE is_in_india_bounds = TRUE
  AND address_zipOrPostcode IS NOT NULL
GROUP BY address_zipOrPostcode;
```

**Coverage gap.** Pincodes outside this table (no in-bounds facility) drop straight to T3's state-only flow with an honest "Pincode not in our coverage" banner. A `district_centroid` fallback was considered but adds a table for ~5% of inputs; deferred to T3 v2 (`track3-plan.md §11`).

**Build dependency:** depends on `facilities_enriched`, so build *after* §7. Slots in as `scripts/silver/08_pincode_centroid.sql`.

**Read pattern:** the app loads the whole table into memory once at boot (~50 KB) for O(1) pincode → lat/lon lookup; not a per-query SQL hit.

---

## 7. Canonical join — `facilities_enriched`

```sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.facilities_enriched AS
WITH facilities_clean AS (
  SELECT
    /* clean_str() applied to every STRING; TRY_CAST on numerics */
    /* derivations from §3.3 computed inline */
    *
  FROM workspace.facilitylens_bronze.facilities
  -- junk filter
  WHERE NOT (n_fields_populated_total < 7 OR name IS NULL OR name LIKE '[%')
),
geo AS (
  SELECT
    fc.*,
    p.district                                          AS pincode_district,
    p.pincode_state,
    p.n_districts_for_pincode                           AS geo_ambiguity,
    /* state normalization from §5.2 */
    CASE UPPER(TRIM(p.pincode_state))
      WHEN 'MAHARASHTRA' THEN 'MAHARASTRA'
      WHEN 'DELHI' THEN 'NCT OF DELHI'
      WHEN 'JAMMU AND KASHMIR' THEN 'JAMMU & KASHMIR'
      WHEN 'ANDAMAN AND NICOBAR ISLANDS' THEN 'ANDAMAN & NICOBAR ISLANDS'
      WHEN 'THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU' THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
      ELSE UPPER(TRIM(p.pincode_state))
    END                                                 AS nfhs_state,
    CASE
      WHEN p.pincode IS NULL          THEN 'unmatched'
      WHEN p.n_districts_for_pincode > 1 THEN 'ambiguous'
      ELSE 'matched'
    END                                                 AS geo_confidence
  FROM facilities_clean fc
  LEFT JOIN workspace.facilitylens_silver.pincode_district_lookup p
    ON fc.address_zipOrPostcode = p.pincode
)
SELECT
  geo.*,
  /* district name normalization for NFHS join */
  COALESCE(m.nfhs_district, geo.pincode_district)       AS nfhs_district
FROM geo
LEFT JOIN workspace.facilitylens_silver.district_name_mapping m
  ON UPPER(TRIM(geo.pincode_district)) = m.pincode_dir_district;
```

T2 then joins `facilities_enriched` to `nfhs_district` on `(UPPER(TRIM(nfhs_district)) = UPPER(TRIM(district_name)) AND nfhs_state = UPPER(TRIM(state_ut)))`.

---

## 8. Gold tables — see `gold-design.md`

Trust formula, desert tier rules, data-quality recommendations, and the Vector Search source projection are all specified in `gold-design.md`. This doc stops at silver — what comes out of silver, and how it's joined and tagged. Every gold table reads from `facilities_enriched` plus the small dimensions (`nfhs_district`, `district_population`, `specialty_taxonomy`).

---

## 9. Build order (silver, solo)

Reference tables first, foundation table next, derived dimensions last. Total ~2 hours.

1. `pincode_district_lookup` — 5 min
2. `district_name_mapping` (CSV → table) — 20 min; hand-authored from the residue in §5
3. `nfhs_district` — 10 min
4. `district_population` — 15 min (Census 2011 already at `/Volumes/workspace/facilitylens_bronze/reference/census2011.csv`; see §6.1)
5. `specialty_taxonomy` — 15 min (12-row INSERT; see §6.2)
6. `facilities_enriched` — 60 min (the bulk; the new `specialty_tags` derivation adds ~10 min vs. the prior version)
7. `pincode_centroid` — 5 min (CTAS over `facilities_enriched`; see §6.3)

After silver lands, gold tables (`trust_scores`, `district_desert_scores`, `data_quality_report`, `facility_index_source`) build per `gold-design.md §7`. The Dash app reads silver + gold directly from the SQL Warehouse — no Lakebase / Postgres mirror.

---

## 10. Open questions

- **DLT vs `CREATE OR REPLACE TABLE`?** Tilt toward plain SQL for 10k rows. DLT only if we want expectations syntax for the demo.
- **Census 2011 district-name residue.** Budget 30 min after first build to extend `district_name_mapping` for the Census↔NFHS mismatches; the same mapping handles both joins.
