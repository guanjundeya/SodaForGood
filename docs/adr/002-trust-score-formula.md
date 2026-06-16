# ADR-002: Trust Score Formula Design

**Status**: Draft
**Date**: 2026-06-15
**Depends on**: ADR-001 (data investigation findings)
**Feeds into**: ADR-003 (uncertainty communication), App implementation

---

## Problem

We need a 0–100 trust score per facility that answers: *"Can this facility actually do what it claims?"*

The original formula (from `team-plan.md`) was designed before we investigated the data:

```
0.30 * source_count + 0.20 * completeness + 0.15 * digital_activity + 0.20 * claim_specificity + 0.15 * cluster_score
```

ADR-001 revealed that several of these signals are broken:
- Source count is inflated by aggregator directories (same 3 sites)
- Cluster score discriminates on exactly 22 of 10,088 records
- `affiliated_staff_presence` and `custom_logo_presence` = 0 for 99.99% of records
- 11% of "populated" procedure fields are phantom data
- `numberDoctors = 1` is a pipeline default, not real

We need a formula that uses **actually validated signals**.

---

## Proposed Formula

```
overall_score = 0.25 * domain_diversity_score
              + 0.20 * completeness_score
              + 0.20 * text_specificity_score
              + 0.15 * digital_activity_score
              + 0.10 * source_count_score
              + 0.05 * authoritative_source_bonus
              + 0.05 * operator_bonus
              - 0.15 if consistency_flag
```

Scaled to 0–100 integer. Floored at 0.

---

## Signal Definitions

### 1. Domain Diversity Score (25%)

**What**: Number of distinct website domains in `source_urls` that independently reference this facility.

**Why strongest signal**: ADR-001 showed "50 sources" often = 50 pages from Practo + Facebook + JustDial. But a facility referenced by 10 *different* domains (hospital's own site + Practo + gov registry + PubMed + local news) is genuinely well-corroborated.

**Computation**:
```sql
LEAST(
  SIZE(COLLECT_SET(REGEXP_EXTRACT(url, 'https?://([^/]+)', 1))) / 15.0,
  1.0
) AS domain_diversity_score
-- from exploded source_urls JSON array
```

Cap at 15 distinct domains = perfect score. Median is ~5-8.

**Tradeoff**: Requires parsing the `source_urls` JSON array and extracting domains — more expensive than raw count. Worth it because it's the single most discriminating signal we found.

### 2. Completeness Score (20%)

**What**: Proportion of 5 key structured fields that are genuinely populated.

**Fields** (0.2 each):
1. `capacity` — `TRY_CAST(capacity AS INT) > 0`
2. `numberDoctors` — `TRY_CAST(numberDoctors AS INT) > 0`
3. `yearEstablished` — not null/empty/string-null
4. `latitude` — not null
5. `address_zipOrPostcode` — not null/empty/string-null

**Why these 5**: They're independent of the text pipeline (GenAI doesn't generate them), so their presence signals the facility was documented in structured registries, not just scraped from marketing pages.

**Tradeoff**: capacity and numberDoctors are 64-75% missing. This means most facilities score 0.4-0.6 here (lat + pincode almost always present). That's fine — it's a differentiator for the well-documented ones without punishing everyone.

### 3. Text Specificity Score (20%)

**What**: Quality of free-text claims, filtering out boilerplate and phantom data.

**Computation**:
```sql
(
  -- Description quality (0-0.33): length beyond boilerplate threshold
  CASE WHEN LENGTH(description) > 50 AND description NOT IN ('Hospital','Clinic','Dental Clinic','Open 24 Hrs','null') THEN 0.33 ELSE 0 END
  +
  -- Procedure quality (0-0.33): non-empty after filtering phantom arrays
  CASE WHEN procedure NOT IN ('[]','[""]','["",""]','null','') AND LENGTH(procedure) > 10 THEN 0.33 ELSE 0 END
  +
  -- Capability richness (0-0.33): 3+ distinct items suggests real documentation
  CASE WHEN SIZE(FROM_JSON(capability, 'ARRAY<STRING>')) >= 3 THEN 0.33 ELSE 0 END
) / 0.99 -- normalize to 0-1
```

**Why needed**: ADR-001 showed "has text" is not a signal — 11% phantom procedures, 6% boilerplate descriptions. This filters to genuine content only.

**Tradeoff**: `FROM_JSON` may fail on malformed arrays. Use `TRY_*` equivalents or wrap in CASE. Also, chain-template procedures (shared across 3-12 Fortis/Apollo branches) will still pass — we accept that as "chain-level verification is better than nothing."

### 4. Digital Activity Score (15%)

**What**: Evidence of recent, active web presence.

**Computation**:
```sql
(
  -- Recency component (0-0.6)
  CASE
    WHEN recency_of_page_update >= '2025-01-01' THEN 0.6
    WHEN recency_of_page_update >= '2024-01-01' THEN 0.4
    WHEN recency_of_page_update >= '2022-01-01' THEN 0.2
    WHEN recency_of_page_update NOT IN ('null','') AND recency_of_page_update IS NOT NULL THEN 0.1
    ELSE 0
  END
  +
  -- Social presence component (0-0.4)
  CASE
    WHEN TRY_CAST(distinct_social_media_presence_count AS INT) >= 4 THEN 0.4
    WHEN TRY_CAST(distinct_social_media_presence_count AS INT) >= 2 THEN 0.25
    WHEN TRY_CAST(distinct_social_media_presence_count AS INT) >= 1 THEN 0.1
    ELSE 0
  END
)
```

**Why**: ADR-001 confirmed `recency_of_page_update` is meaningful when present (85% of public facilities have it). Social media presence count is the only engagement metric with real spread (94% have >=1, 37% have >=5).

**Dropped from original**: `affiliated_staff_presence` (1 facility), `custom_logo_presence` (1 facility), `post_metrics_*` (too sparse).

### 5. Source Count Score (10%)

**What**: Raw number of source references, demoted from original 30% weight.

**Computation**:
```sql
LEAST(SIZE(SPLIT(source_ids, ',')) / 50.0, 1.0)
```

**Why kept but demoted**: ADR-001 showed it IS correlated with richness (3.3x text at 21-50 vs single). It's just inflated. At 10% weight it contributes without dominating.

### 6. Authoritative Source Bonus (5%)

**What**: Binary — does `source_urls` contain references from authoritative domains?

**Authoritative domains**:
- `pmc.ncbi.nlm.nih.gov` / `pubmed.ncbi.nlm.nih.gov` (medical literature)
- `en.wikipedia.org` (notable enough for Wikipedia)
- `*.gov.in` / `*.nic.in` (Indian government registries)
- `nabh.co` (National Accreditation Board for Hospitals)

**Computation**:
```sql
CASE WHEN source_urls RLIKE '(pmc\\.ncbi|pubmed|gov\\.in|nic\\.in|wikipedia\\.org|nabh\\.co)' THEN 1.0 ELSE 0.0 END
```

**Why**: A facility referenced in PubMed or a government health registry has external validation that no number of JustDial listings provides.

### 7. Operator Bonus (5%)

**What**: Public/government facilities get a small boost.

**Computation**:
```sql
CASE
  WHEN operatorTypeId IN ('public','government') THEN 1.0
  WHEN operatorTypeId = 'private' THEN 0.5
  ELSE 0.0
END
```

**Why**: ADR-001 showed public facilities have 85% page-update rate (vs 34% private), 44% more sources, and longer capability text. Government transparency mandates make their data more reliable on average.

### 8. Consistency Flag (-15% penalty)

**What**: Penalize records where fields contradict each other.

**Triggers**:
```sql
-- Large hospital claiming 1-3 doctors
TRY_CAST(capacity AS INT) > 200 AND TRY_CAST(numberDoctors AS INT) BETWEEN 1 AND 3

-- OR corrupted enum fields
facilityTypeId NOT IN ('hospital','clinic','dentist','doctor','pharmacy','farmacy','nursing_home')
AND facilityTypeId IS NOT NULL AND facilityTypeId != 'null'
```

**Why**: 15 confirmed cases of impossible capacity/doctor combinations. These are pipeline artifacts that directly undermine trust — a planner should see "something's wrong with this record."

---

## What Got Dropped (and Why)

| Original Signal | Why Dropped |
|---|---|
| Cluster score (15% weight) | 99% singletons. Discriminates on exactly 22 records. Zero value. |
| `affiliated_staff_presence` | Literally 1 facility in 10,088. |
| `custom_logo_presence` | Literally 1 facility in 10,088. |
| `claim_specificity` via `ai_classify` | Not dropped per se — absorbed into text_specificity_score. But the original plan to classify capability into tiers adds complexity and latency. Recommend deferring AI classification to stretch goal. |

---

## Expected Score Distribution

Based on the signal characteristics:

| Tier | Score Range | Expected % | Typical Facility |
|---|---|---|---|
| Green | 70-100 | ~15-20% | Major hospitals: 50 sources, 10+ domains, full fields, PubMed references, recent page update |
| Amber | 40-69 | ~50-60% | Mid-tier: 15-30 sources, 5-8 domains, partial fields, text is real but thin |
| Red | 0-39 | ~20-30% | Sparse: 1-5 sources, 1-2 domains, missing fields, boilerplate text, or consistency issues |

This seems right for the judges. If everything were Green, the trust score wouldn't mean anything.

---

## Implementation Approach

**Option A** — Pure SQL (recommended for hackathon):
- Single `INSERT OVERWRITE` statement with CTEs
- Runs against warehouse `bbb24d4d4d3c9e07` in one shot
- Domain diversity requires exploding `source_urls` in a CTE — heaviest part
- ~2-3 minutes for 10K rows

**Option B** — SQL + AI Functions:
- Add `ai_classify` for claim_specificity_score as additional dimension
- More sophisticated but costs compute time and risks timeout on 10K rows
- Better for stretch goal / demo polish

**My recommendation**: Start with Option A. Get scores populated fast. If time remains, add `ai_classify` as a bonus dimension that can boost Amber facilities toward Green.

---

## Open Questions for Team

1. **Should the formula be transparent in the UI?** I'd say yes — showing the breakdown is exactly what judges want for "communicate uncertainty." But it adds UI complexity.

2. **Domain diversity parsing**: `source_urls` is a JSON array string. Some entries contain `null` values inside the array. Do we filter those or just let REGEXP_EXTRACT handle them? (Probably just filter.)

3. **Stretch: Should we weight domains by authority?** E.g., PubMed mention = 3x weight vs a random blog. Makes the authoritative_source_bonus less binary. But adds complexity — park for now?

---

## Verification Plan

After computing scores:
```sql
-- Distribution check
SELECT
  CASE WHEN overall_score >= 70 THEN 'Green'
       WHEN overall_score >= 40 THEN 'Amber'
       ELSE 'Red' END AS tier,
  COUNT(*) AS cnt,
  ROUND(AVG(overall_score), 1) AS avg_score
FROM workspace.facilitylens.trust_scores
GROUP BY 1;

-- Spot check: known good facilities should be Green
SELECT name, overall_score FROM workspace.facilitylens.trust_scores
WHERE name IN ('Fortis Hospital, Gurugram', 'Tata Memorial Hospital', 'Medanta The Medicity');

-- Spot check: junk should be Red
SELECT name, overall_score FROM workspace.facilitylens.trust_scores
WHERE overall_score < 20 LIMIT 10;

-- Sanity: consistency-flagged should never be Green
SELECT COUNT(*) FROM workspace.facilitylens.trust_scores
WHERE consistency_flag = TRUE AND overall_score >= 70;
-- Expected: 0
```
