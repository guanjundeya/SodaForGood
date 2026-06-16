# ADR-002: Track 1 — Facility Trust Desk

**Status**: Proposed
**Date**: 2026-06-15
**Track**: Facility Trust Desk
**Question**: Can a facility actually do what it claims?

## Context

Virtue Foundation's dataset contains 10,088 healthcare facilities across India. Facilities claim capabilities (cardiac surgery, MRI, etc.) via free-text fields extracted from web crawls. These claims are unverified. Non-technical planners need a way to assess how much evidence supports each claim without needing to read raw data.

The judges specifically emphasize: "Your website says it can do post-cardiology — how do you know that's true? Delegate this notion of certainty to the user."

## Decision

Build a **Trust Score pipeline** that quantifies evidence strength (not truth) per facility, with cited raw text so users can verify claims themselves.

## Approach

### 1. Trust Score Formula (Revised per ADR-001)

```
overall_score = 0.25 * domain_diversity_score     (distinct domains in source_urls, not raw count)
              + 0.20 * completeness_score          (5 key fields, filtered for empty/boilerplate)
              + 0.15 * digital_activity_score       (page update recency + social presence count)
              + 0.25 * claim_specificity_score      (ai_classify on capability+procedure+equipment)
              + 0.15 * text_quality_score           (description length, non-empty procedures, non-boilerplate)
              - 0.15 if consistency_flag            (capacity/doctor mismatch, corrupted type fields)
```

Scaled to 0–100 integer.

### 2. Source Corroboration (Primary Signal)

Per ADR-001, raw source count is inflated by directory aggregation. Instead:

- Extract distinct domains from `source_urls` (Practo, JustDial, Facebook, government sites, etc.)
- Weight authoritative sources higher (pmc.ncbi.nlm.nih.gov, wikipedia, government .gov.in/.nic.in)
- Score: `MIN(distinct_domains / 8, 1.0)` — capped at 8 distinct domains for full score

### 3. Claim Specificity via AI Functions

Use `ai_classify` on concatenated capability + procedure text:

```sql
ai_classify(
  capability_text,
  ARRAY('specialist_surgical', 'specialist_medical', 'general_with_specifics', 'general_vague', 'boilerplate_only')
)
```

Scoring:
- `specialist_surgical` → 1.0 (e.g., "robotic-assisted cardiac bypass")
- `specialist_medical` → 0.8 (e.g., "nephrology dialysis unit")
- `general_with_specifics` → 0.6 (e.g., "24/7 emergency care, 50-bed ICU")
- `general_vague` → 0.3 (e.g., "healthcare services")
- `boilerplate_only` → 0.1 (e.g., "Hospital")

### 4. Cross-Field Consistency Checks

Flag anomalies as negative signals (penalty, not disqualification):

| Anomaly | Condition | Penalty |
|---|---|---|
| Capacity/doctor mismatch | `capacity > 200 AND numberDoctors BETWEEN 1 AND 3` | -15 pts |
| Corrupted type field | `facilityTypeId` contains URL/JSON/hex | -10 pts |
| Geo outlier | lat/lon outside India bounds | -5 pts |
| Type/claim mismatch | `facilityTypeId = 'clinic'` claiming major surgical procedures | -10 pts |

### 5. Citation UX

For every trust score displayed, show:
- The raw source text snippets that contributed to the score
- Which sources mentioned which claims (e.g., "Practo listing mentions cardiac surgery; JustDial confirms")
- A breakdown of score components so users understand WHY a score is high/low

### 6. Uncertainty Badge

| Badge | Condition |
|---|---|
| Green (High Evidence) | score >= 70 AND distinct_domains >= 3 AND geo_confidence = 'matched' |
| Amber (Moderate Evidence) | score 40–69, OR geo_confidence = 'ambiguous', OR distinct_domains <= 2 |
| Red (Weak Evidence) | score < 40, OR distinct_domains = 0, OR geo_confidence = 'unmatched' |

## Implementation

### SQL Pipeline (runs once, materializes to `workspace.facilitylens.trust_scores`)

1. Compute `domain_diversity_score` from `source_urls` using `REGEXP_EXTRACT_ALL` + `SIZE(ARRAY_DISTINCT(...))`
2. Compute `completeness_score` with boilerplate/empty filtering per ADR-001
3. Compute `digital_activity_score` from `recency_of_page_update` + `distinct_social_media_presence_count`
4. Run `ai_classify` batch on capability+procedure text for `claim_specificity_score`
5. Compute `text_quality_score` from description length + procedure array size + equipment specificity
6. Apply consistency penalties
7. Combine into final 0–100 score + badge assignment

### App Pages

- **Trust Board** (`pages/trust_board.py`): Searchable/filterable list sorted by trust score, badge visible
- **Facility Card** (`components/facility_card.py`): Detail panel showing score breakdown, raw cited text, anomaly flags

## Consequences

### Positive
- Users see evidence, not black-box scores
- Judges can verify citation requirement is met
- Uncertainty is explicit (badge + component breakdown)

### Negative
- `ai_classify` batch over 10K rows costs compute time (run once, cache in table)
- Domain extraction from `source_urls` requires regex parsing of messy comma-delimited URLs
- 35% of facilities lack page update data — digital activity score is partial

### Risks
- AI classification quality depends on prompt engineering — need to validate sample outputs
- "Boilerplate" detection threshold is subjective — may need user-tunable sensitivity
