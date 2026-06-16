# ADR-003: Track 2 — Medical Desert Planner

**Status**: Proposed
**Date**: 2026-06-15
**Track**: Medical Desert Planner
**Question**: Where are the real, highest-risk gaps in care?

## Context

A medical desert is a geographic area where population health needs exceed available healthcare capacity. Virtue Foundation uses this concept to match surgical teams to underserved areas. The challenge: distinguishing true deserts (no care exists) from data gaps (care exists but wasn't crawled) and combining facility density with actual health burden data.

We have three datasets that chain together: facilities (10K) → pincode directory (166K) → NFHS-5 health indicators (706 districts).

## Decision

Build a **District Desert Score** that combines health burden (demand) with facility coverage and quality (supply), explicitly flagging districts where "no data" may mean "not crawled" rather than "no facilities."

## Approach

### 1. Desert Score Formula

```
desert_score = 0.40 * health_burden_index          (NFHS-5: anaemia, diabetes, hypertension)
             + 0.30 * inverse_facility_density      (fewer facilities per district = higher score)
             + 0.20 * inverse_trust_quality         (low avg trust of existing facilities = higher score)
             + 0.10 * specialty_gap_score           (missing specialty coverage)
```

Scaled to 0–100. Higher score = worse desert = higher priority for intervention.

### 2. Health Burden Index (Demand Side)

Use ONLY DOUBLE columns from NFHS-5 (STRING columns contain `*` and `(n)` values):

```sql
health_burden_index = (
    COALESCE(all_w15_49_who_are_anaemic_pct, 0) / 100
  + COALESCE(w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct, 0) / 100
  + COALESCE(m15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct, 0) / 100
  + COALESCE(w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct, 0) / 100
  + COALESCE(m15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct, 0) / 100
  + (1 - COALESCE(institutional_birth_5y_pct, 100) / 100)  -- inverse: low institutional birth = gap
) / 6
```

### 3. Facility Density (Supply Side)

Join chain: facilities → pincode (deduplicated) → district → NFHS-5

```sql
-- Deduplicate pincode directory first (7.5% of pincodes map to 2+ districts)
WITH pincode_dedup AS (
  SELECT CAST(pincode AS STRING) AS pincode,
    FIRST(TRIM(district)) AS district,
    FIRST(TRIM(statename)) AS statename,
    COUNT(DISTINCT TRIM(district)) AS ambiguity_count
  FROM india_post_pincode_directory
  GROUP BY pincode
)
-- Count facilities per district
SELECT district, COUNT(*) AS facility_count,
  AVG(trust_score) AS avg_trust,
  COUNT(CASE WHEN trust_score >= 70 THEN 1 END) AS high_trust_count
FROM facilities f
JOIN pincode_dedup p ON f.address_zipOrPostcode = p.pincode
GROUP BY district
```

Density scoring: `1 - MIN(facility_count / 50, 1.0)` — districts with 50+ facilities get 0 (no desert); districts with 0 get 1.0 (maximum desert).

### 4. Specialty Gap Detection

Use `ai_classify` results from Track 1 to tag each facility's specialty categories:

```
Categories: cardiac, oncology, maternal, orthopedic, dental, ophthalmology, 
            general_surgery, emergency, diagnostic_imaging, dialysis
```

Per district, compute which specialties are present among facilities with trust >= 40. Missing specialties contribute to `specialty_gap_score`:

```
specialty_gap_score = missing_specialties / total_specialty_categories
```

### 5. The "No Data" Problem

**Critical**: 244 NFHS districts (35%) have zero matched facilities. This does NOT necessarily mean they're deserts — the web crawl may not have covered them.

Three-tier classification:

| Tier | Condition | Display |
|---|---|---|
| **Confirmed Desert** | District has facilities BUT avg trust < 40 AND high health burden | Red — "Facilities exist but evidence is weak" |
| **Likely Desert** | District has 0-2 facilities AND high health burden | Orange — "Very few facilities found" |
| **Data Gap** | District has 0 facilities, any health burden | Gray — "No facility data available — may be crawl gap" |

### 6. Geographic Confidence Propagation

Each facility gets a `geo_confidence` flag from the pincode join:
- `matched` (92.5% of pincodes are 1:1)
- `ambiguous` (7.5% map to 2+ districts)
- `unmatched` (no pincode match)

Districts where >30% of facilities have `ambiguous` or `unmatched` geo_confidence get a warning: "District assignment uncertain for some facilities."

## Implementation

### SQL Pipeline (materializes to `workspace.facilitylens.district_desert_scores`)

1. Compute health_burden_index per NFHS-5 district (706 rows)
2. Join facilities → pincode → district, count per district
3. Pull avg trust score per district from `trust_scores` table (depends on Track 1)
4. Run specialty classification and compute gaps per district
5. Combine into final 0–100 desert score + tier assignment

### App Pages

- **Desert Map** (`pages/desert.py`): Choropleth or scatter map colored by desert score tier
- **District Detail**: Click a district to see health burden breakdown, facility list, specialty gaps
- **Overlay on Trust Board**: When viewing a facility, show its district's desert context

## Consequences

### Positive
- Planners can prioritize districts for intervention with quantified need
- Explicit separation of "confirmed desert" vs "data gap" prevents false conclusions
- Specialty gaps enable targeted team matching (Virtue Foundation's core mission)

### Negative
- Depends on Track 1 trust scores being computed first (pipeline dependency)
- NFHS-5 join covers only 65% of facility-matched districts — partial coverage
- No population data in our dataset — can't do true per-capita analysis (health burden % is a proxy)

### Risks
- District name matching between pincode directory and NFHS-5 may have inconsistencies (spelling, transliteration) — need fuzzy matching or manual mapping
- 35% "no data" districts could be misinterpreted by users despite our labeling
