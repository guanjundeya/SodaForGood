# ADR-006: Three-Table Join Plan & Quality Metrics

**Status**: Investigated  
**Date**: 2026-06-15  
**Author**: Yafan Tang  
**Context**: We need to join `facilities`, `india_post_pincode_directory`, and `nfhs_5_district_health_indicators` to produce a unified view that answers: "What does this facility claim, where is it, and how badly does that area need healthcare?"

---

## Join Strategy

```
facilities (10,088 rows)
    │
    │  LEFT JOIN on: CAST(pincode_deduped.pincode AS STRING) = f.address_zipOrPostcode
    ▼
india_post_pincode_directory (165,627 rows → deduplicated to ~19,586 rows)
    │
    │  LEFT JOIN on: UPPER(TRIM(pincode_deduped.district)) = UPPER(TRIM(n.district_name))
    ▼
nfhs_5_district_health_indicators (706 rows)
```

### Why LEFT JOINs (not INNER)

We must preserve ALL 10,088 facilities in the output — unmatched facilities get `geo_confidence = 'unmatched'` and NULL health indicators. This supports the uncertainty communication requirement (Req #5).

---

## Step-by-Step SQL Plan

### Step 1: Deduplicate Pincode Directory

The pincode directory has multiple post offices per pincode. We need one row per pincode with a single district assignment.

```sql
CREATE OR REPLACE TEMP VIEW pincode_deduped AS
SELECT
  CAST(pincode AS STRING) AS pincode,
  FIRST(TRIM(district)) AS district,
  FIRST(TRIM(statename)) AS statename,
  COUNT(DISTINCT TRIM(district)) AS n_districts_for_pincode
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.india_post_pincode_directory
GROUP BY pincode;
```

**`n_districts_for_pincode`** drives `geo_confidence`:
- `1` → `'matched'`
- `2+` → `'ambiguous'`

### Step 2: Join Facilities → Pincode (geo resolution)

```sql
CREATE OR REPLACE TEMP VIEW facilities_with_geo AS
SELECT
  f.*,
  p.district,
  p.statename AS pincode_state,
  p.n_districts_for_pincode,
  CASE
    WHEN p.pincode IS NULL THEN 'unmatched'
    WHEN p.n_districts_for_pincode > 1 THEN 'ambiguous'
    ELSE 'matched'
  END AS geo_confidence
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities f
LEFT JOIN pincode_deduped p
  ON f.address_zipOrPostcode = p.pincode
WHERE f.name IS NOT NULL
  AND f.name != 'null'
  AND f.name NOT LIKE '[%';
```

### Step 3: Join Geo-Resolved Facilities → NFHS-5 (health burden)

```sql
CREATE OR REPLACE TEMP VIEW facilities_full AS
SELECT
  fg.*,
  n.all_w15_49_who_are_anaemic_pct AS anaemia_pct,
  n.w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct AS diabetes_pct,
  n.w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct AS hypertension_pct,
  n.institutional_birth_5y_pct,
  n.fp_unmet_total_cm_w15_49_7_pct AS unmet_fp_pct,
  n.women_age_30_49_years_ever_undergone_a_cervical_screen_pct AS cervical_screen_pct,
  n.households_surveyed AS nfhs_sample_size,
  CASE
    WHEN n.district_name IS NOT NULL THEN 'matched'
    ELSE 'unmatched'
  END AS health_data_confidence
FROM facilities_with_geo fg
LEFT JOIN databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.nfhs_5_district_health_indicators n
  ON UPPER(TRIM(fg.district)) = UPPER(TRIM(n.district_name));
```

---

## Join Quality Metrics

These metrics measure how well the join worked and where uncertainty lies. Run after executing the join to assess data quality.

### Metric 1: Join Coverage Rate

**What it measures**: What % of facilities successfully linked to each downstream table.

```sql
SELECT
  COUNT(*) AS total_facilities,
  SUM(CASE WHEN geo_confidence = 'matched' THEN 1 ELSE 0 END) AS geo_matched,
  SUM(CASE WHEN geo_confidence = 'ambiguous' THEN 1 ELSE 0 END) AS geo_ambiguous,
  SUM(CASE WHEN geo_confidence = 'unmatched' THEN 1 ELSE 0 END) AS geo_unmatched,
  SUM(CASE WHEN health_data_confidence = 'matched' THEN 1 ELSE 0 END) AS health_matched,
  SUM(CASE WHEN health_data_confidence = 'unmatched' THEN 1 ELSE 0 END) AS health_unmatched,
  -- Percentages
  ROUND(100.0 * SUM(CASE WHEN geo_confidence = 'matched' THEN 1 ELSE 0 END) / COUNT(*), 1) AS geo_match_pct,
  ROUND(100.0 * SUM(CASE WHEN health_data_confidence = 'matched' THEN 1 ELSE 0 END) / COUNT(*), 1) AS health_match_pct
FROM facilities_full;
```

**Expected**: ~87% geo matched, ~7% ambiguous, ~5% unmatched. ~60% health matched (since only 65% of NFHS districts have facilities).

**Threshold**: If geo_match_pct < 80%, investigate pincode formatting issues.

---

### Metric 2: Row Fan-Out Ratio

**What it measures**: Did the join multiply rows? A ratio > 1.0 indicates duplicate matches (bad).

```sql
SELECT
  ROUND(COUNT(*) * 1.0 / (SELECT COUNT(*) FROM facilities WHERE name IS NOT NULL AND name != 'null' AND name NOT LIKE '[%'), 4) AS fanout_ratio
FROM facilities_full;
```

**Target**: Exactly `1.0000`. Any value > 1.0 means our pincode deduplication or NFHS join is creating duplicates.

**Action if > 1.0**: Add `DISTINCT` or further deduplicate the offending join key.

---

### Metric 3: Pincode Ambiguity Distribution

**What it measures**: How many facilities sit in pincodes that map to multiple districts (weakening our district assignment).

```sql
SELECT
  n_districts_for_pincode,
  COUNT(*) AS facility_count,
  ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER(), 1) AS pct
FROM facilities_with_geo
WHERE geo_confidence != 'unmatched'
GROUP BY n_districts_for_pincode
ORDER BY n_districts_for_pincode;
```

**Expected**: ~92% have 1 district, ~7% have 2, <1% have 3+.

---

### Metric 4: NFHS District Coverage (reverse direction)

**What it measures**: What % of NFHS districts have at least one facility linked to them. Districts with zero facilities are potential medical desert signals OR data gaps.

```sql
SELECT
  COUNT(DISTINCT n.district_name) AS total_nfhs_districts,
  COUNT(DISTINCT CASE WHEN fg.unique_id IS NOT NULL THEN n.district_name END) AS districts_with_facilities,
  COUNT(DISTINCT CASE WHEN fg.unique_id IS NULL THEN n.district_name END) AS districts_without_facilities,
  ROUND(100.0 * COUNT(DISTINCT CASE WHEN fg.unique_id IS NOT NULL THEN n.district_name END) / COUNT(DISTINCT n.district_name), 1) AS coverage_pct
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.nfhs_5_district_health_indicators n
LEFT JOIN facilities_with_geo fg
  ON UPPER(TRIM(fg.district)) = UPPER(TRIM(n.district_name));
```

**Expected**: ~65% coverage. The 35% gap must be communicated as "no facility data available" (not "no facilities exist").

---

### Metric 5: District Name Fuzzy Match Loss

**What it measures**: How many facilities have a district (from pincode join) but FAIL to match any NFHS district — indicating a naming mismatch rather than a true data gap.

```sql
SELECT
  fg.district,
  fg.pincode_state,
  COUNT(*) AS lost_facilities
FROM facilities_with_geo fg
LEFT JOIN databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.nfhs_5_district_health_indicators n
  ON UPPER(TRIM(fg.district)) = UPPER(TRIM(n.district_name))
WHERE fg.geo_confidence != 'unmatched'
  AND n.district_name IS NULL
GROUP BY fg.district, fg.pincode_state
ORDER BY lost_facilities DESC
LIMIT 20;
```

**Why this matters**: If many facilities have a district from the pincode table but can't match NFHS, it means district names don't align between tables (spelling differences, abbreviations, renamed districts). These need a manual mapping table or fuzzy matching.

**Action**: If > 200 facilities are lost here, build a `district_name_mapping` lookup to reconcile naming differences.

---

### Metric 6: State-Level Cross-Validation

**What it measures**: Does the state from the pincode table agree with `address_stateOrRegion` from the facilities table? Disagreement signals wrong pincode assignment.

```sql
SELECT
  COUNT(*) AS total_with_both,
  SUM(CASE WHEN UPPER(TRIM(fg.pincode_state)) = UPPER(TRIM(fg.address_stateOrRegion)) THEN 1 ELSE 0 END) AS state_agrees,
  SUM(CASE WHEN UPPER(TRIM(fg.pincode_state)) != UPPER(TRIM(fg.address_stateOrRegion)) THEN 1 ELSE 0 END) AS state_disagrees,
  ROUND(100.0 * SUM(CASE WHEN UPPER(TRIM(fg.pincode_state)) = UPPER(TRIM(fg.address_stateOrRegion)) THEN 1 ELSE 0 END) / COUNT(*), 1) AS agreement_pct
FROM facilities_with_geo fg
WHERE fg.geo_confidence != 'unmatched'
  AND fg.address_stateOrRegion IS NOT NULL
  AND fg.address_stateOrRegion != 'null'
  AND TRIM(fg.address_stateOrRegion) != '';
```

**Target**: > 95% agreement. If < 90%, the pincode data or facility state data has quality issues.

**Caveat**: State naming varies ("Tamil Nadu" vs "TAMIL NADU" vs "TN") — normalize before comparing.

---

### Metric 7: Health Burden Completeness After Join

**What it measures**: Of the facilities that matched to NFHS data, how many key health indicators are actually populated (not NULL or suppressed)?

```sql
SELECT
  COUNT(*) AS facilities_with_health_data,
  SUM(CASE WHEN anaemia_pct IS NOT NULL THEN 1 ELSE 0 END) AS has_anaemia,
  SUM(CASE WHEN diabetes_pct IS NOT NULL THEN 1 ELSE 0 END) AS has_diabetes,
  SUM(CASE WHEN hypertension_pct IS NOT NULL THEN 1 ELSE 0 END) AS has_hypertension,
  ROUND(AVG(
    (CASE WHEN anaemia_pct IS NOT NULL THEN 1 ELSE 0 END) +
    (CASE WHEN diabetes_pct IS NOT NULL THEN 1 ELSE 0 END) +
    (CASE WHEN hypertension_pct IS NOT NULL THEN 1 ELSE 0 END)
  ) / 3.0, 3) AS avg_indicator_completeness
FROM facilities_full
WHERE health_data_confidence = 'matched';
```

**Target**: > 90% indicator completeness for matched facilities (since we're only using DOUBLE columns).

---

## Summary: Quality Dashboard

| Metric | What It Catches | Target | Action If Fails |
|---|---|---|---|
| **Coverage Rate** | Broken join keys | >80% geo, >55% health | Check pincode format/casting |
| **Fan-Out Ratio** | Duplicate matches | Exactly 1.0 | Re-deduplicate join table |
| **Ambiguity Distribution** | Weak district assignment | <10% ambiguous | Flag in UI, don't hide |
| **NFHS Coverage** | Medical desert vs data gap | ~65% | Label "no data" vs "no facility" |
| **Fuzzy Match Loss** | Naming mismatches | <200 lost | Build mapping table |
| **State Cross-Validation** | Wrong pincode assignment | >95% agree | Investigate mismatches |
| **Indicator Completeness** | Suppressed NFHS values | >90% | Only use DOUBLE columns |

---

---

## Investigation Results (2026-06-15)

### Metric 1: Join Coverage Rate

| Measure | Count | % |
|---|---|---|
| Total facilities (after junk filter) | 10,100 | 100% |
| Geo: matched | 9,138 | **90.5%** |
| Geo: ambiguous | 516 | 5.1% |
| Geo: unmatched | 446 | 4.4% |
| Health: matched | 8,037 | **79.6%** |
| Health: unmatched | 2,063 | 20.4% |

**Verdict**: PASS. Geo coverage (90.5%) exceeds 80% target. Health coverage (79.6%) significantly exceeds 55% target — better than the 65% expected from the data-analysis doc.

---

### Metric 2: Fan-Out Ratio

| Measure | Value |
|---|---|
| Base facility count | 10,014 |
| After full join | 10,100 |
| **Fan-out ratio** | **1.0086** |

**Verdict**: SLIGHT FAIL. 86 extra rows from NFHS duplicate district names.

**Root cause**: 8 district names appear in NFHS for 2 different states (e.g., "Aurangabad" in Bihar AND Maharashtra). When facilities in these districts join, they match both NFHS rows.

| Duplicate District | States |
|---|---|
| Aurangabad | Bihar, Maharashtra |
| Balrampur | Chhattisgarh, Uttar Pradesh |
| Bijapur | Chhattisgarh, Karnataka |
| Bilaspur | Chhattisgarh, Himachal Pradesh |
| Chandel | Manipur, Mizoram |
| Hamirpur | Himachal Pradesh, Uttar Pradesh |
| Pratapgarh | Rajasthan, Uttar Pradesh |
| Raigarh | Chhattisgarh, Maharashtra |

**Fix**: Add state to the NFHS join condition:

```sql
ON UPPER(TRIM(fg.district)) = UPPER(TRIM(n.district_name))
AND UPPER(TRIM(fg.pincode_state)) = UPPER(TRIM(n.state_ut))  -- disambiguate
```

**Caveat**: State names differ between pincode directory and NFHS (see Metric 6b below) — need a state mapping too.

---

### Metric 3: Pincode Ambiguity Distribution

| Districts per Pincode | Facilities | % |
|---|---|---|
| 1 (clean) | 9,055 | **94.6%** |
| 2 (ambiguous) | 486 | 5.1% |
| 3 | 25 | 0.3% |
| 4 | 2 | 0.0% |

**Verdict**: PASS. 94.6% unambiguous — better than the 92.5% expected.

---

### Metric 4: NFHS District Coverage (reverse)

| Measure | Count |
|---|---|
| Total NFHS districts | 698 |
| Districts with ≥1 facility | 454 (65.0%) |
| Districts with 0 facilities | 244 (35.0%) |

**Verdict**: AS EXPECTED. 35% of health districts have no linked facilities. These must be labeled "no facility data available" in the app — not "no facilities exist."

---

### Metric 5: District Name Fuzzy Match Loss

| Measure | Value |
|---|---|
| Facilities with geo match (pincode join succeeded) | 9,654 |
| Lost at NFHS join (have district but no NFHS match) | **1,554 (16.1%)** |
| Distinct unmatched district names | **99** |

**Verdict**: FAIL — significantly above the 200-facility threshold. A mapping table is required.

**Top 10 losses** (district name from pincode dir → what NFHS uses):

| Pincode Directory Name | State | Lost Facilities | NFHS Equivalent |
|---|---|---|---|
| BENGALURU URBAN | Karnataka | 287 | **Bangalore** |
| GURUGRAM | Haryana | 140 | **Gurgaon** |
| MEDCHAL MALKAJGIRI | Telangana | 96 | **Medchal-Malkajgiri** (hyphen) |
| 24 PARAGANAS NORTH | West Bengal | 70 | **North Twenty Four Pargana** |
| NTR | Andhra Pradesh | 63 | *(new district, not in NFHS-5)* |
| PRAYAGRAJ | Uttar Pradesh | 56 | **Allahabad** |
| RAIGAD | Maharashtra | 56 | **Raigarh** (Maharashtra) |
| VISAKHAPATANAM | Andhra Pradesh | 52 | **Visakhapatnam** |
| KAMRUP METRO | Assam | 49 | *(split district, not in NFHS-5)* |
| S.A.S Nagar | Punjab | 44 | *(Mohali/SAS Nagar, may not exist in NFHS)* |

**Pattern categories**:
1. **Renamed cities** (post-NFHS-5): Bengaluru←Bangalore, Gurugram←Gurgaon, Prayagraj←Allahabad
2. **Spelling/format differences**: Medchal Malkajgiri vs Medchal-Malkajgiri, Visakhapatanam vs Visakhapatnam
3. **Number vs word**: 24 Paraganas North vs North Twenty Four Pargana
4. **New districts** (created after NFHS-5 2019-21): NTR, Kamrup Metro — genuinely no NFHS data exists

**Action**: Build a ~50-row `district_name_mapping` table to recover ~1,200+ facilities.

---

### Metric 6: State Cross-Validation

| Measure | Value |
|---|---|
| Facilities with both states | 9,568 |
| State agrees | 9,132 (**95.4%**) |
| State disagrees | 436 (4.6%) |

**Verdict**: PASS (barely). 95.4% agreement exceeds 95% threshold.

#### Metric 6b: State Name Mismatches Between Tables

The following state names differ between the pincode directory and NFHS:

| Pincode Directory | NFHS-5 | Same Place |
|---|---|---|
| MAHARASHTRA | MAHARASTRA | Yes (typo in NFHS) |
| DELHI | NCT OF DELHI | Yes |
| JAMMU AND KASHMIR | JAMMU & KASHMIR | Yes |
| ANDAMAN AND NICOBAR ISLANDS | ANDAMAN & NICOBAR ISLANDS | Yes |
| THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU | DADRA AND NAGAR HAVELI & DAMAN AND DIU | Yes |

**Action**: Need a 5-row state mapping in addition to the district mapping.

---

### Metric 7: Health Burden Completeness

| Measure | Value |
|---|---|
| Facilities with health data | 8,100 |
| Has anaemia % | 8,100 (**100%**) |
| Has diabetes % | 8,100 (**100%**) |
| Has hypertension % | 8,100 (**100%**) |

**Verdict**: PERFECT PASS. All DOUBLE indicator columns are fully populated for matched facilities. No suppressed values in the columns we selected.

---

## Summary: Actual vs Target

| # | Metric | Target | Actual | Verdict |
|---|---|---|---|---|
| 1 | Geo Coverage | >80% | **90.5%** | PASS |
| 1 | Health Coverage | >55% | **79.6%** | PASS |
| 2 | Fan-Out Ratio | 1.0000 | **1.0086** | MINOR FAIL (fix: add state to join) |
| 3 | Ambiguity | <10% | **5.4%** | PASS |
| 4 | NFHS District Coverage | ~65% | **65.0%** | AS EXPECTED |
| 5 | Fuzzy Match Loss | <200 facilities | **1,554** | FAIL (need mapping table) |
| 6 | State Agreement | >95% | **95.4%** | PASS (borderline) |
| 7 | Indicator Completeness | >90% | **100%** | PASS |

---

## Revised Join Strategy (Based on Investigation)

Two fixes needed before materializing:

### Fix 1: State-aware NFHS join (eliminates fan-out)

```sql
-- Add state name normalization
CASE pincode_state
  WHEN 'MAHARASHTRA' THEN 'MAHARASTRA'
  WHEN 'DELHI' THEN 'NCT OF DELHI'
  WHEN 'JAMMU AND KASHMIR' THEN 'JAMMU & KASHMIR'
  WHEN 'ANDAMAN AND NICOBAR ISLANDS' THEN 'ANDAMAN & NICOBAR ISLANDS'
  WHEN 'THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU' THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
  ELSE pincode_state
END AS nfhs_state

-- Then join on BOTH district AND state
ON UPPER(TRIM(fg.district)) = UPPER(TRIM(n.district_name))
AND UPPER(TRIM(fg.nfhs_state)) = UPPER(TRIM(n.state_ut))
```

### Fix 2: District name mapping table (~50 rows)

Create `workspace.facilitylens.district_name_mapping`:

```sql
CREATE TABLE workspace.facilitylens.district_name_mapping (
  pincode_district STRING,    -- name from india_post_pincode_directory
  pincode_state STRING,       -- state from india_post_pincode_directory
  nfhs_district STRING,       -- matching name in nfhs_5 table
  nfhs_state STRING,          -- matching state in nfhs_5 table
  mapping_type STRING         -- 'renamed' | 'spelling' | 'format' | 'split' | 'new_district'
);
```

Priority mappings (recovers ~1,200 facilities):

| pincode_district | nfhs_district | type | facilities recovered |
|---|---|---|---|
| BENGALURU URBAN | Bangalore | renamed | 287 |
| GURUGRAM | Gurgaon | renamed | 140 |
| MEDCHAL MALKAJGIRI | Medchal-Malkajgiri | spelling | 96 |
| 24 PARAGANAS NORTH | North Twenty Four Pargana | format | 70 |
| PRAYAGRAJ | Allahabad | renamed | 56 |
| RAIGAD | Raigarh | spelling | 56 |
| VISAKHAPATANAM | Visakhapatnam | spelling | 52 |
| DARJEELING | Darjiling | spelling | 42 |
| HOWRAH | Haora | spelling | 26 |
| PASCHIM BARDHAMAN | Paschim Barddhaman | spelling | 26 |

---

## Next Steps

1. **Build district_name_mapping table** — ~50 rows covering the 99 unmatched districts (some are genuinely new districts with no NFHS data)
2. **Implement state-aware join** with state normalization CASE expression
3. **Re-run metrics** to confirm fan-out = 1.0 and loss < 200
4. **Materialize** as `workspace.facilitylens.facilities_enriched`
5. **Propagate confidence columns** (`geo_confidence`, `health_data_confidence`) to app layer

---

## Risks & Mitigations (Updated)

| Risk | Likelihood | Status | Mitigation |
|---|---|---|---|
| Pincode stored differently (leading zeros, spaces) | Medium | **Resolved** — TRIM + CAST works at 90.5% | No further action |
| NFHS district names don't match pincode directory | **Confirmed** | **1,554 lost** | Build ~50-row mapping table |
| Fan-out from ambiguous pincodes | Low | **Resolved** — only 5.4% | `FIRST()` in dedup is sufficient |
| Fan-out from NFHS duplicate districts | Confirmed | **86 rows** | Add state to join condition |
| NULL pincode in facilities | Low (4.4%) | As expected | LEFT JOIN preserves with `unmatched` flag |
| New districts not in NFHS-5 | Confirmed | ~5 districts (NTR, Kamrup Metro, etc.) | Label as "no health data (district created after survey)" |
