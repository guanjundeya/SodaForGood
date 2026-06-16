# ADR-005: Track 4 — Data Readiness Desk

**Status**: Proposed
**Date**: 2026-06-15
**Track**: Data Readiness Desk
**Question**: What must be fixed before planning can trust the data?

## Context

The FDR pipeline produces 10,088 facility records with known quality issues: string "null" values, cross-column contamination, non-numeric garbage in numeric fields, entity resolution artifacts, and unverified free-text claims. Before any downstream planning (trust scoring, desert mapping, referrals) can be reliable, someone must systematically identify, prioritize, and fix these issues. The judges frame this as: "If we're going to have this data set, how can we vet it?"

## Decision

Build a **Data Quality Triage Dashboard** that automatically detects issues, prioritizes them by downstream impact, and lets users curate records through a review workflow with persistent decisions.

## Approach

### 1. Automated Quality Audit — Issue Taxonomy

| Category | Detection Rule | Count | Severity |
|---|---|---|---|
| **Junk records** | < 3 populated fields after null filtering | ~54 | Critical |
| **Corrupted type fields** | `facilityTypeId` or `operatorTypeId` contains URL/JSON/hex | 33 | High |
| **Non-numeric in numeric cols** | `TRY_CAST(capacity AS INT) IS NULL AND capacity != 'null'` | 3 | High |
| **Geo outliers** | lat/lon outside India bounds (6.5-37.5°N, 68-97.5°E) | 6 | High |
| **Duplicate suspects** | Same name + city + state as another record | 32 | Medium |
| **Pincode mismatch** | `address_zipOrPostcode` not in pincode directory | 520 | Medium |
| **Capacity/doctor anomaly** | `capacity > 200 AND numberDoctors BETWEEN 1 AND 3` | 15 | Medium |
| **Empty text masquerading** | procedure = `'[]'` or `'[""]'` but marked as populated | 1,083 | Medium |
| **Boilerplate claims** | description = "Hospital" OR capability[0] only generic phrase | ~1,500 | Low |
| **Missing key fields** | capacity OR numberDoctors OR yearEstablished is null | ~7,500 | Low (expected) |

### 2. Impact-Weighted Priority Queue

Not all issues are equal. Prioritize by **downstream impact**:

```
fix_priority = issue_severity_weight
             * facility_importance         (source count + capacity proxy)
             * downstream_dependency_count (how many features break)
```

Facility importance scoring:
- 50 sources, 500+ beds → high importance (fixing this helps trust scoring + desert mapping)
- 1 source, no capacity → low importance (fixing won't materially change outputs)

Example prioritization:
1. Medanta (1,391 beds, 50 sources) showing `numberDoctors=1` → HIGH (affects trust consistency check for a major facility)
2. Corrupted `facilityTypeId` with 50 sources → HIGH (can't classify facility type)
3. Unknown clinic with no pincode → LOW (doesn't affect aggregate desert scores much)

### 3. Completeness Dashboard

Visual per-field report showing:

| Metric | Display |
|---|---|
| Field coverage % (true, after null filtering) | Horizontal bar chart |
| Coverage by facility type | Grouped bars (hospital vs clinic vs dentist) |
| Coverage by state | Heatmap on map |
| Coverage trend by source count bucket | Line chart (more sources → more complete?) |

Key insight to surface: "The dataset has 98% text coverage but only 25% numeric coverage. Trust any text-based analysis; be skeptical of numeric aggregations."

### 4. Duplicate Detection

Beyond the 11 confirmed entity-resolution pairs:

```sql
-- Name + location similarity
SELECT a.unique_id, b.unique_id,
  a.name, b.name,
  ai_similarity(a.name, b.name) AS name_sim,
  -- Same pincode
  a.address_zipOrPostcode = b.address_zipOrPostcode AS same_pincode
FROM facilities a
JOIN facilities b ON a.unique_id < b.unique_id
  AND a.address_zipOrPostcode = b.address_zipOrPostcode
  AND ai_similarity(a.name, b.name) > 0.8
```

Surface candidate duplicates for human review. Don't auto-merge — let users decide.

### 5. User Curation Workflow

Each record can be assigned a **review status**:

| Status | Meaning | User Action |
|---|---|---|
| `unreviewed` | Default state | — |
| `verified` | User confirmed data is correct | Clicked "Verify" after checking |
| `needs_fix` | User identified a problem | Added note describing the issue |
| `flagged` | Record should be excluded from analysis | Clicked "Flag as unreliable" |
| `duplicate` | User confirmed it's a duplicate of another | Linked to canonical record |

Persist to `workspace.facilitylens.user_reviews` table:

```sql
CREATE TABLE user_reviews (
  facility_id STRING,
  review_status STRING,
  reviewer_note STRING,
  reviewed_at TIMESTAMP,
  linked_facility_id STRING  -- for duplicates
)
```

### 6. Data Quality Score (Per-Record)

A single 0–100 score reflecting how "ready" a record is for downstream use:

```
readiness_score = 0.30 * field_completeness       (populated key fields / total key fields)
                + 0.25 * type_validity            (valid facilityTypeId + operatorTypeId)
                + 0.20 * geo_validity             (valid lat/lon in bounds + matched pincode)
                + 0.15 * text_quality             (non-empty, non-boilerplate, parseable JSON arrays)
                + 0.10 * numeric_consistency      (no capacity/doctor anomalies, valid casts)
```

### 7. Aggregate Readiness Report

Summary stats for the whole dataset:

- **Records ready for analysis**: X% (readiness >= 70)
- **Records needing review**: Y% (readiness 40-69)
- **Records unreliable**: Z% (readiness < 40)
- **Top issues to fix** (ranked by fix_priority × frequency)
- **Estimated effort**: "Reviewing the top 100 priority records would improve dataset coverage from X% to Y%"

## Implementation

### SQL Pipeline (materializes to `workspace.facilitylens.data_quality_issues`)

1. Run all detection rules, output one row per (facility_id, issue_type, severity, detail)
2. Compute `facility_importance` score
3. Compute `fix_priority` ranking
4. Compute per-record `readiness_score`
5. Aggregate into summary stats

### App Pages

- **Data Quality Overview** (`pages/data_quality.py`): Summary stats + top issues
- **Fix Queue** (`pages/fix_queue.py`): Prioritized list of records needing review
- **Record Review** (modal or panel): Shows all issues for one record, user can verify/flag/note
- **Progress Tracker**: How many records reviewed, readiness improvement over time

## Consequences

### Positive
- Gives planners confidence in which parts of the dataset they CAN trust
- Prioritized queue means limited review time is spent on highest-impact records
- User decisions persist — the dataset improves as people use the app
- Judges see explicit uncertainty communication: "38% of records are analysis-ready"

### Negative
- `ai_similarity` over all same-pincode pairs is O(n²) per pincode — may need batching
- Some issues (missing capacity) are unfixable from this data alone — user can only acknowledge, not fix
- Review workflow UX needs to be very simple for non-technical users

### Risks
- Users may interpret "readiness score" as "facility quality" — need clear labeling that this is DATA quality, not facility quality
- Fix priority assumes downstream features are defined — coupling to Tracks 1-3
- Volume of issues (~1,500+ medium/low) may overwhelm users — need smart defaults and batch actions
