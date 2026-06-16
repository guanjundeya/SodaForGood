> **ARCHIVED — 2026-06-16.** Folded into [`silver-design.md`](silver-design.md) §5 (district + state name normalization) and §7 (canonical join SQL). The numeric findings here (1,554 facilities lost, 86 fan-out rows, etc.) are still authoritative — they're cited in `silver-design.md`. Read this doc for the diagnostic detail behind the mapping table; build from `silver-design.md`.

---

# Three-Table Join Investigation Report

**Date**: 2026-06-15  
**Goal**: Join `facilities` → `india_post_pincode_directory` → `nfhs_5_district_health_indicators` and measure quality.

---

## TL;DR

The join works. 90.5% of facilities resolve to a district, 79.6% get health data attached. Two fixable problems:

1. **1,554 facilities lose health data** because district names don't match between tables (Bengaluru vs Bangalore, Gurugram vs Gurgaon). Fix: ~50-row mapping table.
2. **86 extra rows** from NFHS districts with the same name in different states. Fix: add state to the join condition.

After fixes, expected outcome: fan-out = 1.0, health coverage ~88-90%.

---

## Join Chain

```
facilities (10,088)
  → LEFT JOIN on address_zipOrPostcode = CAST(pincode AS STRING)
india_post_pincode_directory (165,627 → deduplicated to 19,586)
  → LEFT JOIN on UPPER(TRIM(district)) = UPPER(TRIM(district_name))
nfhs_5_district_health_indicators (706)
```

---

## Metric Results

| # | Metric | Target | Actual | Verdict |
|---|---|---|---|---|
| 1 | Geo coverage | >80% | **90.5%** | PASS |
| 1 | Health coverage | >55% | **79.6%** | PASS |
| 2 | Fan-out ratio | 1.0000 | **1.0086** | MINOR FAIL |
| 3 | Pincode ambiguity | <10% | **5.4%** | PASS |
| 4 | NFHS district coverage (reverse) | ~65% | **65.0%** | AS EXPECTED |
| 5 | District name match loss | <200 facilities | **1,554** | FAIL |
| 6 | State cross-validation | >95% | **95.4%** | PASS (borderline) |
| 7 | Health indicator completeness | >90% | **100%** | PERFECT |

---

## Geo Confidence Breakdown

| Category | Facilities | % |
|---|---|---|
| Matched (1 district per pincode) | 9,138 | 90.5% |
| Ambiguous (2+ districts per pincode) | 516 | 5.1% |
| Unmatched (no pincode match) | 446 | 4.4% |

---

## Problem 1: District Name Mismatches (1,554 facilities lost)

99 distinct district names from the pincode directory don't match any NFHS district. Three categories:

**Renamed cities (post-NFHS-5 survey)**:
| Pincode Dir | NFHS-5 | Facilities Lost |
|---|---|---|
| BENGALURU URBAN | Bangalore | 287 |
| GURUGRAM | Gurgaon | 140 |
| PRAYAGRAJ | Allahabad | 56 |

**Spelling/format differences**:
| Pincode Dir | NFHS-5 | Facilities Lost |
|---|---|---|
| MEDCHAL MALKAJGIRI | Medchal-Malkajgiri | 96 |
| VISAKHAPATANAM | Visakhapatnam | 52 |
| DARJEELING | Darjiling | 42 |
| HOWRAH | Haora | 26 |
| PASCHIM BARDHAMAN | Paschim Barddhaman | 26 |

**Structural differences**:
| Pincode Dir | NFHS-5 | Facilities Lost |
|---|---|---|
| 24 PARAGANAS NORTH | North Twenty Four Pargana | 70 |

**New districts (no NFHS data exists)**:
| Pincode Dir | State | Facilities Lost |
|---|---|---|
| NTR | Andhra Pradesh | 63 |
| KAMRUP METRO | Assam | 49 |
| S.A.S Nagar | Punjab | 44 |

**Fix**: Build a `district_name_mapping` table (~50 rows). Recovers ~1,200 of the 1,554 lost. The remainder are genuinely new districts created after NFHS-5 (2019-21) — label as "no health survey data available."

---

## Problem 2: NFHS Duplicate District Names (86 extra rows)

8 district names appear in 2 different states in NFHS:

| District | State 1 | State 2 |
|---|---|---|
| Aurangabad | Bihar | Maharashtra |
| Balrampur | Chhattisgarh | Uttar Pradesh |
| Bijapur | Chhattisgarh | Karnataka |
| Bilaspur | Chhattisgarh | Himachal Pradesh |
| Chandel | Manipur | Mizoram |
| Hamirpur | Himachal Pradesh | Uttar Pradesh |
| Pratapgarh | Rajasthan | Uttar Pradesh |
| Raigarh | Chhattisgarh | Maharashtra |

A facility in "Aurangabad, Maharashtra" joins to BOTH the Bihar and Maharashtra NFHS rows → fan-out.

**Fix**: Add state to the join. But state names also differ between tables:

| Pincode Directory | NFHS-5 |
|---|---|
| MAHARASHTRA | MAHARASTRA (typo) |
| DELHI | NCT OF DELHI |
| JAMMU AND KASHMIR | JAMMU & KASHMIR |
| ANDAMAN AND NICOBAR ISLANDS | ANDAMAN & NICOBAR ISLANDS |

Need a 5-row state normalization CASE expression.

---

## ADR-001 Interactions

| ADR-001 Finding | Impact on Join |
|---|---|
| `unique_id` not unique (11 dupes) | No impact on join itself, but need surrogate PK for materialized table |
| ~50-60 duplicate facilities | Each dupe gets its own health data row — inflates per-district supply counts for desert scoring |
| 54 junk rows | Current `name`-based filter catches most; tighten to `fields_populated >= 7` to be safe |
| Phantom procedures (11%) | No join impact, but downstream "facilities offering procedure X per district" would be inflated |
| `numberDoctors = 1` default | No join impact, but "total doctors per district" aggregation would be garbage |

**Recommended pre-filter** (combines junk + duplicate handling):

```sql
WHERE f.name IS NOT NULL
  AND f.name != 'null'
  AND f.name NOT LIKE '[%'
  AND fields_populated >= 7  -- drops 118 sparse rows
```

Plus a post-join `suspected_duplicate` flag column for downstream consumers to optionally exclude.

---

## Corrected Join Query (Final)

```sql
WITH pincode_deduped AS (
  SELECT
    CAST(pincode AS STRING) AS pincode,
    FIRST(TRIM(district)) AS district,
    FIRST(TRIM(statename)) AS statename,
    COUNT(DISTINCT TRIM(district)) AS n_districts_for_pincode
  FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.india_post_pincode_directory
  GROUP BY pincode
),

state_normalized AS (
  SELECT *,
    CASE UPPER(TRIM(statename))
      WHEN 'MAHARASHTRA' THEN 'MAHARASTRA'
      WHEN 'DELHI' THEN 'NCT OF DELHI'
      WHEN 'JAMMU AND KASHMIR' THEN 'JAMMU & KASHMIR'
      WHEN 'ANDAMAN AND NICOBAR ISLANDS' THEN 'ANDAMAN & NICOBAR ISLANDS'
      WHEN 'THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU' THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
      ELSE UPPER(TRIM(statename))
    END AS nfhs_state
  FROM pincode_deduped
),

-- TODO: Create and use workspace.facilitylens.district_name_mapping here
-- COALESCE(m.nfhs_district, p.district) AS resolved_district

facilities_with_geo AS (
  SELECT
    f.*,
    p.district,
    p.statename AS pincode_state,
    p.nfhs_state,
    p.n_districts_for_pincode,
    CASE
      WHEN p.pincode IS NULL THEN 'unmatched'
      WHEN p.n_districts_for_pincode > 1 THEN 'ambiguous'
      ELSE 'matched'
    END AS geo_confidence
  FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities f
  LEFT JOIN state_normalized p
    ON f.address_zipOrPostcode = p.pincode
  WHERE f.name IS NOT NULL
    AND f.name != 'null'
    AND f.name NOT LIKE '[%'
)

SELECT
  fg.*,
  n.all_w15_49_who_are_anaemic_pct AS anaemia_pct,
  n.w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct AS diabetes_pct,
  n.w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct AS hypertension_pct,
  n.institutional_birth_5y_pct,
  n.fp_unmet_total_cm_w15_49_7_pct AS unmet_fp_pct,
  n.women_age_30_49_years_ever_undergone_a_cervical_screen_pct AS cervical_screen_pct,
  n.households_surveyed AS nfhs_sample_size,
  CASE WHEN n.district_name IS NOT NULL THEN 'matched' ELSE 'unmatched' END AS health_data_confidence
FROM facilities_with_geo fg
LEFT JOIN databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.nfhs_5_district_health_indicators n
  ON UPPER(TRIM(fg.district)) = UPPER(TRIM(n.district_name))
  AND fg.nfhs_state = UPPER(TRIM(n.state_ut));  -- prevents fan-out from duplicate district names
```

---

## Next Steps

1. **Build `district_name_mapping`** — ~50 rows, recovers ~1,200 facilities
2. **Add state normalization** — 5-row CASE expression (done in query above)
3. **Re-run metrics** — confirm fan-out = 1.0 and loss drops from 1,554 to ~350
4. **Add surrogate PK** — `ROW_NUMBER()` or hash-based, for Lakebase sync
5. **Add `suspected_duplicate` flag** — `ROW_NUMBER() OVER (PARTITION BY LOWER(TRIM(name)), city, state)`
6. **Materialize** as `workspace.facilitylens.facilities_enriched`
