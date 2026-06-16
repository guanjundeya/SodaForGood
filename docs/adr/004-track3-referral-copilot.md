# ADR-004: Track 3 — Referral Copilot

**Status**: Proposed
**Date**: 2026-06-15
**Track**: Referral Copilot
**Question**: Where should a patient or coordinator go?

## Context

Virtue Foundation's mission is to match surgical teams to locations where they can target patients who need them. A referral copilot helps coordinators answer: "Given a patient at location X who needs specialty Y, which facility should they go to?" This requires combining capability matching, geographic proximity, and trust assessment into a ranked recommendation — with uncertainty propagated throughout.

## Decision

Build a **Referral Engine** that takes a user query (specialty need + location) and returns ranked facility recommendations with trust-weighted scoring, distance, and explicit confidence levels per recommendation.

## Approach

### 1. Capability Taxonomy

Normalize the messy free-text into a searchable taxonomy using AI Functions:

```sql
ai_extract(
  CONCAT(capability, ' | ', procedure, ' | ', equipment),
  ARRAY('specialties', 'procedures', 'equipment_types')
)
```

Then classify into standardized categories:

```sql
ai_classify(
  extracted_specialties,
  ARRAY('cardiac_surgery', 'orthopedics', 'oncology', 'neurology', 'ophthalmology',
        'maternal_care', 'dialysis', 'diagnostic_imaging', 'dental', 'general_surgery',
        'emergency_medicine', 'pediatrics', 'dermatology', 'ent', 'urology')
)
```

Store as a many-to-many mapping: `facility_id → [specialty_1, specialty_2, ...]`

### 2. Matching Algorithm

Given user input: `(need: string, location: lat/lon or pincode, max_distance_km: int)`

```
Step 1: Filter facilities WHERE classified_specialties CONTAINS need
Step 2: Compute distance using Haversine formula on lat/lon
Step 3: Filter WHERE distance <= max_distance_km (default 100km)
Step 4: Score and rank
```

### 3. Ranking Formula

```
referral_score = 0.40 * trust_score_normalized       (from Track 1, 0-1)
               + 0.25 * capability_match_strength    (exact match vs partial vs inferred)
               + 0.20 * inverse_distance_normalized  (closer = higher)
               + 0.15 * capacity_signal              (bed count if available, else neutral)
```

Capability match strength tiers:
- **Exact** (1.0): Facility's classified specialty directly matches the need
- **Partial** (0.6): Related specialty (e.g., need "cardiac" → facility has "general_surgery" + "emergency_medicine")
- **Inferred** (0.3): Raw text mentions the term but classification didn't pick it up

### 4. Distance Computation

```sql
-- Haversine formula in SQL
6371 * ACOS(
  COS(RADIANS(query_lat)) * COS(RADIANS(f.latitude)) *
  COS(RADIANS(f.longitude) - RADIANS(query_lon)) +
  SIN(RADIANS(query_lat)) * SIN(RADIANS(f.latitude))
) AS distance_km
```

98.8% of facilities have valid lat/lon. The 1.2% without coordinates are excluded from distance-based ranking but shown in a "location unknown" section.

### 5. Uncertainty Propagation

Each recommendation shows a confidence level derived from:

| Factor | Low Confidence Trigger |
|---|---|
| Trust score | < 40 on the facility |
| Match type | "Inferred" rather than "Exact" |
| Source coverage | Only 1 source mentions the claimed capability |
| Data freshness | Page not updated since before 2023 |
| Geo accuracy | Pincode is ambiguous (maps to 2+ districts) |

Display as: "Recommended with HIGH / MODERATE / LOW confidence" alongside the raw evidence.

Example output:
> **Medanta The Medicity** — 12km away
> Confidence: MODERATE
> - Cardiac surgery mentioned in 4 sources (Practo, JustDial, official website, Facebook)
> - Trust score: 72/100
> - ⚠️ Doctor count data is unreliable (shows 1 for a 1,391-bed hospital)

### 6. User Interaction

- **Search**: Free-text input ("I need cardiac surgery near Gurgaon") parsed via `ai_extract` for specialty + location
- **Results**: Ranked list with distance, trust badge, confidence, and expandable evidence
- **Actions**: Shortlist, add notes ("called — confirmed availability"), flag ("closed permanently")
- **Override**: User can manually boost/demote a facility based on field knowledge

## Implementation

### Prerequisite Tables

- `workspace.facilitylens.trust_scores` (from Track 1)
- `workspace.facilitylens.facility_specialties` (new — ai_classify output, many-to-many)

### Query Flow (runtime, not batch)

1. Parse user query → (specialty, lat, lon, radius)
2. Filter `facility_specialties` for matching specialty
3. Join to `facilities` for lat/lon, join to `trust_scores` for score
4. Compute distance, apply ranking formula
5. Return top 20 with evidence snippets

### App Pages

- **Referral Search** (`pages/referral.py`): Input form + results list
- **Facility Card** (shared with Track 1): Shows evidence when user clicks a result
- **My Work** (`pages/my_work.py`): Saved shortlists and notes from referral searches

## Consequences

### Positive
- Directly addresses Virtue Foundation's core mission (matching teams to locations)
- Combines all three data signals (text claims, trust evidence, geography)
- Natural extension of Tracks 1+2 — reuses their outputs

### Negative
- Requires pre-computed specialty taxonomy (batch AI Functions job)
- Real-time Haversine over 10K rows per query — may need spatial indexing or pre-bucketing
- Free-text query parsing may misinterpret user intent without confirmation step

### Risks
- ai_classify accuracy on medical specialties is unvalidated — incorrect classifications lead to missed or wrong recommendations
- Users may over-trust ranked results despite "LOW confidence" warnings
- No real-time verification — a facility may have closed since the last crawl
