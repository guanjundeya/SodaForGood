# ADR-007: MVP Data Contract — Unblocking App Development

**Status**: Accepted
**Date**: 2026-06-15
**Decision**: Ship a three-tier data contract that unblocks all app routes immediately, accepts known gaps vs ADRs 002–005, and relies on Vector Search to compensate for missing structured tables.

## Context

As of 2026-06-15, the `workspace.facilitylens` schema contains only raw source mirrors:
- `facilities` (10,088 rows)
- `india_post_pincode_directory` (165,627 rows)
- `nfhs_5_district_health_indicators` (706 rows)

None of the computed gold tables exist yet. The app developer is blocked on all 7 routes. ADRs 002–005 describe a rich data model with ~8 tables and multiple AI-powered features. We cannot build all of it before the app needs data to develop against.

**Constraint**: Hackathon timeline — app must be demonstrable within hours, not days.

## Decision

Three-tier delivery plan. Each tier is independently useful and unlocks incremental app functionality.

---

## Tier 1 — Unblock App Development (target: +1.5 hr)

### Tables

| Table | Source SQL | Rows | Unblocks |
|---|---|---|---|
| `facilities_enriched` | `pipeline/01_facilities_enriched.sql` | 10,088 | ALL routes (base table for everything) |
| `trust_scores` | `pipeline/02_trust_scores.sql` | 10,088 | Trust Board, Map, Facility Detail, Referral |
| `user_reviews` | `pipeline/05_user_reviews.sql` | 0 (DDL) | My Work, all user interaction |

### Dependencies

```
facilities + india_post_pincode_directory
        │
        ▼
  facilities_enriched (pincode join only — no AI, no NFHS)
        │
        ▼
  trust_scores (depends on ai_classify OR hardcoded fallback)
```

### Fallback: `ai_classify` unavailable on Free Edition

If `ai_classify` errors, hardcode `claim_specificity_score = 0.5` for all rows. This loses one subscore's granularity (20% weight) but keeps the formula structurally sound. Backfill when `ai_classify` is confirmed available.

### What the app can render with Tier 1 alone

- **Trust Board**: Full list, sorted by score, with uncertainty badges
- **Map View**: All facilities plotted, colored by trust tier
- **Facility Detail**: Score breakdown, evidence summary, user actions
- **My Work**: User notes/shortlists/flags (via `user_reviews`)
- **Referral** (stub): Layout ready, wired to `agents.py` fallback path (SQL filter on state + capability LIKE)

---

## Tier 2 — Complete All Routes (target: +2.5 hr)

### Tables

| Table | Source SQL | Rows | Unblocks |
|---|---|---|---|
| `district_desert_scores` | `pipeline/03_district_desert_scores.sql` | ~706 | Desert Analysis route |
| `data_quality_report` | `pipeline/04_data_quality_report.sql` | 7–10 | Data Readiness route |

### Dependencies

```
facilities_enriched + trust_scores + nfhs_5_district_health_indicators
        │
        ▼
  district_desert_scores (three-table join)

facilities (raw — no upstream dep)
        │
        ▼
  data_quality_report (column-level audit)
```

### What the app gains

- **Desert Analysis**: Choropleth by district, tier classification, drill-down
- **Data Readiness**: Per-column completeness bars, consistency issue counts, recommendations

---

## Tier 3 — AI Services + Depth Features (target: +3–4 hr)

### Services

| Artifact | Route | Depends on |
|---|---|---|
| VS endpoint + delta_sync index | Referral Copilot (semantic search) | `facilities_enriched` with CDF enabled |
| MAS Supervisor (3 sub-agents) | Referral, Trust detail, Desert narrative | VS index ONLINE + all gold tables |
| Genie Space | Embedded widget on Trust Board | Schema access grant |

### Optional enrichment tables (if time permits)

| Table | ADR source | Purpose |
|---|---|---|
| `facility_specialties` | ADR-003, ADR-004 | Per-facility specialty classification → enables specialty gap in desert scores |
| `data_quality_issues` | ADR-005 | Per-record detected issues → enables triage queue |
| Per-record `readiness_score` | ADR-005 | Computed column on issues → enables prioritized review |

---

## Tradeoffs vs Full ADR Vision

### What we gain

| Gain | Why it matters |
|---|---|
| App unblocked in <2hr | Developer can build all UI, callbacks, and integration wiring in parallel with data pipeline work |
| Progressive enhancement | Each tier adds value independently — demo is viable at any checkpoint |
| VS compensates for missing taxonomy | Semantic search handles "maternal care in Rajasthan" without pre-computed `facility_specialties` table |
| Simplified desert formula | 2-factor (`burden − supply`) is explainable to non-technical judges in one sentence |

### What we lose

| Loss | ADR affected | Impact | Mitigation |
|---|---|---|---|
| No specialty gap per district | ADR-003 | Can't answer "which district is missing cardiac surgery specifically" | Desert narrative from MAS agent can approximate this from raw text |
| No structured referral taxonomy | ADR-004 | No explicit "exact/partial/inferred" match tiers | VS similarity score serves as continuous proxy; `match_reason` in MAS output provides explanation |
| No distance-based ranking | ADR-004 | Can't filter by "within 50km" | State-level filtering via VS metadata filter; lat/lon available for client-side distance compute |
| No per-record triage queue | ADR-005 | Data Readiness is summary-only, not actionable per-record | Aggregate stats still satisfy the judges' "how can we vet it?" requirement; `user_reviews` supports per-record actions when a user finds a problem |
| Simplified trust citation | ADR-002 | `evidence_summary` is a formatted string, not per-source raw text | Sufficient for badge + tooltip; full source text is in `facilities_enriched` fields for drill-down |

### Irreversible vs reversible

| Decision | Reversible? |
|---|---|
| `trust_scores` formula weights | Yes — rerun SQL, Lakebase re-syncs |
| Hardcoded `claim_specificity_score = 0.5` | Yes — backfill when `ai_classify` available |
| VS semantic search over structured taxonomy | Yes — taxonomy can layer on top later |
| 2-factor desert formula | Yes — add specialty_gap_score column later without breaking existing queries |
| **Dropping per-record triage** | **Partially** — adding it later requires new table + new app page, but doesn't break existing pages |

---

## Success Metrics

### Tier 1 Complete (gate: app development unblocked)

- [ ] `SELECT COUNT(*) FROM workspace.facilitylens.facilities_enriched` = 10,088
- [ ] `SELECT COUNT(*) FROM workspace.facilitylens.trust_scores` = 10,088
- [ ] `overall_score` range spans 0–100, no NaN/NULL values
- [ ] `geo_confidence` distribution: ~92% matched, ~7% ambiguous, ~1% unmatched
- [ ] `user_reviews` table exists and accepts INSERT
- [ ] App developer confirms: Trust Board renders, uncertainty badges display correctly

### Tier 2 Complete (gate: all routes functional)

- [ ] `SELECT COUNT(*) FROM workspace.facilitylens.district_desert_scores` >= 500 (districts with any data)
- [ ] `desert_tier` distribution includes all 4 tiers (Confirmed/Likely/Data Gap/Adequate)
- [ ] `data_quality_report` has 7+ rows; `numberDoctors` true_missing_pct ≈ 64%
- [ ] App developer confirms: Desert page renders choropleth, Data Readiness shows bar charts

### Tier 3 Complete (gate: demo-ready)

- [ ] VS query `"cardiac surgery Rajasthan"` returns semantically relevant results (not just keyword matches)
- [ ] MAS `referral_agent` returns top-3 with trust badges and evidence
- [ ] MAS `trust_agent` returns score breakdown JSON for a given facility_id
- [ ] App `referral_query()` renders results in Referral tab with confidence indicators
- [ ] Genie widget loads in iframe

### Demo Day Bar (minimum viable demo)

- [ ] All 7 routes navigate without error
- [ ] Trust Board shows 10K+ facilities with uncertainty badges
- [ ] Clicking a facility shows score breakdown + raw cited text
- [ ] Desert map shows tier classification with "Data Gap" explicitly labeled
- [ ] Referral search returns ranked results with confidence levels
- [ ] Data Readiness shows field coverage + at least one "what to fix" recommendation
- [ ] User can shortlist, note, and flag — actions persist across page reload
- [ ] No score or recommendation is shown without supporting evidence

---

## Execution Plan

```
[NOW]       Run 01_facilities_enriched.sql (no deps, 2 min)
            Test ai_classify with 1-row query (10 sec)
                ├─ Works → run 02_trust_scores.sql as-is
                └─ Fails → run 02_trust_scores.sql with hardcoded 0.5
            Run 05_user_reviews.sql (DDL, instant)
            ─── TIER 1 COMPLETE ───

[+30 min]   Run 04_data_quality_report.sql (no upstream dep)
            Run 03_district_desert_scores.sql (needs Tier 1 tables)
            ─── TIER 2 COMPLETE ───

[+1.5 hr]   Create facility_index_source table (CDF enabled)
            Create VS endpoint + delta_sync index (~20 min build)
            ─── VS ONLINE ───

[+2.5 hr]   Configure KA + MAS supervisor
            Deliver env vars to app team
            ─── TIER 3 COMPLETE ───

[+3 hr]     OPTIONAL: facility_specialties + data_quality_issues
            (only if demo run reveals these gaps are visible to judges)
```

## Consequences

### Positive
- App team unblocked within first execution window
- Every route has a real data path — no mocked/fake data in the demo
- Graceful degradation: app works without AI services (VS/MAS), just less smart
- Formula and schema are forward-compatible with the full ADR vision

### Negative
- Judges who probe "show me which specialties are missing in this district" will get a narrative answer (from MAS) rather than structured data
- Data Readiness page is informational only — no fix queue means users can't systematically triage issues
- Referral ranking lacks distance component — results are trust-weighted but not proximity-aware

### Decision Criteria for Tier 3 Optional Tables

Build `facility_specialties` IF:
- `ai_classify` works on Free Edition AND
- Time remains after Tier 3 core (VS + MAS) AND
- Practice demo run shows the specialty gap question comes up naturally

Build `data_quality_issues` IF:
- Time remains after all other work AND
- The Data Readiness page feels too thin with only 7 rows of summary stats

---

## References

- ADR-002: Track 1 — Facility Trust Desk (trust formula, citation UX)
- ADR-003: Track 2 — Medical Desert Planner (desert formula, specialty gaps)
- ADR-004: Track 3 — Referral Copilot (ranking formula, taxonomy)
- ADR-005: Track 4 — Data Readiness Desk (per-record triage, priority queue)
- ADR-006: Three-Table Join Plan (pincode dedup, NFHS join)
- `pipeline/*.sql`: Canonical SQL for each table
- `app/DESIGN_DOC.md`: Component contracts
- `agent/DESIGN.md`: VS + MAS implementation details
