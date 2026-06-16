# FacilityLens Design Document

**Project**: FacilityLens — Trust-Scored Healthcare Facility Intelligence  
**Hackathon**: Apps & Agents for Good 2026 (Databricks DAIS)  
**Date**: 2026-06-15  
**Tracks covered**: All 4 (Facility Trust Desk, Medical Desert Planner, Referral Copilot, Data Readiness Desk)

> ⚠️ **Most of this doc is superseded — read CLAUDE.md + the track plans first.**
> Specific things in this doc that are no longer accurate:
> - **§3 / §4 architecture diagrams** — MAS (Agent Bricks supervisor), AIBI
>   dashboards, and Lakebase / Postgres mirror are NOT in v1. The app reads
>   the SQL Warehouse directly; T3 calls Vector Search REST; T4 embeds a
>   Genie Space iframe. See `CLAUDE.md` and `agent/README.md`.
> - **§3.3 env table** — drop `MAS_ENDPOINT_URL`, `VS_ENDPOINT_URL` (renamed
>   to `VS_ENDPOINT_NAME`), `PGSCHEMA`. Canonical env contract is in
>   `CLAUDE.md` "App env contract".
> - **§5 data model + §9 trust formula** — pre-redesign 7-component score
>   and old `workspace.facilitylens.*` single-schema layout. Canonical:
>   - `docs/context/silver-design.md` — silver foundation under
>     `workspace.facilitylens_silver.*`
>   - `docs/context/gold-design.md` — 5-component trust formula, desert
>     tier ordering, data quality report, VS source projection
>   - `docs/track{1,2,3,4}-plan.md` — UI scope per track (all 4 tracks
>     shipped; no "Coming soon" stubs remain)
>
> The narrative sections (problem, personas, demo flow) below are still
> useful orientation, but trust nothing schema- or env-shaped from this doc.

---

## 1. Problem Statement

Virtue Foundation maintains a knowledge graph of healthcare facilities across 72 low-income countries. In India alone, the dataset covers 10,088 facilities — but the data is messy, incomplete, and full of unverified claims. A non-technical planner needs to:

- Determine whether a facility can actually deliver the care it claims (Trust)
- Identify geographic areas with critical care gaps (Deserts)
- Route patients or medical teams to the best-fit facility (Referral)
- Understand what data quality issues exist before acting on it (Readiness)

The core challenge: **communicating uncertainty honestly** rather than presenting weak evidence as fact.

---

## 2. Raw Data Sources

All data resides in Unity Catalog under:  
`databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset`

### 2.1 Facilities Table

| Property | Value |
|----------|-------|
| Rows | 10,088 |
| Columns | 49 (all STRING except latitude/longitude as DOUBLE) |
| Origin | Foundational Data Refresh (FDR) pipeline: web crawl + GenAI extraction + entity resolution |

**Column groups:**
- **Identity**: `unique_id`, `name`, `organization_type`, `source_types`, `source_ids`, `source_content_id`, `source_urls`, `source`
- **Contact**: `phone_numbers`, `officialPhone`, `email`, `websites`, `officialWebsite`, `facebookLink`
- **Location**: `address_line1/2/3`, `address_city`, `address_stateOrRegion`, `address_zipOrPostcode`, `address_country`, `latitude`, `longitude`
- **Facility details**: `facilityTypeId`, `operatorTypeId`, `yearEstablished`, `numberDoctors`, `capacity`, `specialties`, `procedure`, `equipment`, `capability`
- **Engagement signals**: `recency_of_page_update`, `distinct_social_media_presence_count`, `affiliated_staff_presence`, `custom_logo_presence`, `engagement_metrics_n_followers/likes/engagements`
- **Entity resolution**: `cluster_id`

**Critical data quality issues:**
- Missing values stored as the literal string `"null"` — not SQL NULL
- True missing rates are 5-75x higher than naive NULL counts suggest
- `numberDoctors`: 64% truly missing; `capacity`: 75%; `yearEstablished`: 52%
- `capability`, `procedure`, `equipment` are JSON arrays stored as strings
- `source_ids` is a comma-delimited string (count via `SIZE(SPLIT(source_ids, ','))`)
- Cross-field inconsistencies: hospitals with 1,391 beds but 1 doctor (extraction artifact)
- 9,948 of 10,088 facilities are entity-resolution singletons (cluster_size=1)

**Guard clause for all queries:**
```sql
WHERE col != 'null' AND TRIM(col) != '' AND col IS NOT NULL
```

### 2.2 India Post Pincode Directory

| Property | Value |
|----------|-------|
| Rows | 165,627 |
| Purpose | Map facility pincode to district/state |
| Join key | `address_zipOrPostcode = CAST(pincode AS STRING)` |
| Match rate | 94.8% (520 facilities unmatched) |

**Issue**: 7.7% of pincodes map to more than one district. Must deduplicate to `FIRST(district)` per pincode before joining, and expose a `geo_confidence` flag: `matched` | `ambiguous` | `unmatched`.

### 2.3 NFHS-5 District Health Indicators

| Property | Value |
|----------|-------|
| Rows | 706 (one per district) |
| Purpose | District-level health burden for medical desert scoring |
| Key columns (DOUBLE) | Anaemia %, diabetes %, hypertension %, institutional births % |

**Issues:**
- `district_name` and `state_ut` have trailing spaces — always `TRIM()`
- Several columns are STRING type containing `*` (suppressed) and `(n)` (estimated) values — only aggregate DOUBLE columns
- Join strategy: `UPPER(TRIM(facility.district)) = UPPER(TRIM(nfhs.district_name))`

---

## 3. Application Framework

### 3.1 Technology Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| Frontend | Plotly Dash + Bootstrap | Multi-page app with 7 routes |
| Database | Databricks SQL Warehouse (`bbb24d4d4d3c9e07`) | All reads via SQL Statements API with 120s TTL cache |
| User persistence | UC Delta table `workspace.facilitylens.user_reviews` | Notes, shortlists, flags |
| Data pipeline | SQL tasks via DAB job | Silver + Gold layer ETL (manual trigger) |
| AI/ML | AI Functions, Vector Search, MAS (Agent Bricks) | Claim classification, semantic search, multi-agent referral |
| NLP exploration | Genie Space | Natural language SQL (requires `GENIE_SPACE_ID` env var) |
| Deployment | Databricks Apps + DAB (Asset Bundle) | Serverless hosting + CI/CD |

### 3.2 Application Structure

```
app/
  app.py                   # Dash entry point, routing, navbar
  app.yaml                 # Databricks App manifest (command + env vars)
  db.py                    # SQL Warehouse helpers (query, query_df, execute, write_review)
  agents.py                # MAS REST client + Vector Search fallback
  requirements.txt
  pages/
    trust_board.py         # Step 1: searchable/filterable facility list with trust badges
    facility_detail.py     # Facility deep-dive: score breakdown, raw evidence, user actions
    map_view.py            # Map View: Plotly scatter_mapbox colored by trust tier
    desert.py              # Step 3: bar chart + table of medical desert districts
    referral.py            # Step 2: semantic search + MAS-powered referral copilot
    data_readiness.py      # Step 4: data quality matrix + Genie Space embed
    my_work.py             # Step 5: user workspace (notes, shortlists, flags, CSV export)
  components/
    uncertainty_badge.py   # Green/Amber/Red pill badge + tooltip
    facility_card.py       # Reusable detail panel with raw evidence accordions
    genie_widget.py        # iframe embed for Genie Space
```

### 3.3 Environment Configuration

| Variable | Configured in app.yaml | Purpose |
|----------|------------------------|---------|
| `WAREHOUSE_ID` | Yes (`bbb24d4d4d3c9e07`) | SQL Warehouse for all reads and writes |
| `DATABRICKS_HOST` | Yes | Workspace URL |
| `MAS_ENDPOINT_URL` | Yes | Multi-agent supervisor endpoint |
| `VS_ENDPOINT_URL` | Yes | Vector Search endpoint (referral fallback) |
| `VS_INDEX_NAME` | Yes | VS index name |
| `PGSCHEMA` | Yes (`facilitylens`) | Lakebase schema name (legacy, unused by db.py) |
| `GENIE_SPACE_ID` | **Not set** | Genie Space embed — tab shows placeholder until configured |
| `DATABRICKS_TOKEN` / `MAS_TOKEN` | Not set (uses SDK auth) | Token for MAS + VS calls |
| `DEV_USER_ID` | Not set (optional) | Override user identity in local dev |

---

## 4. Architecture

```
                     Unity Catalog (raw source)
                     databricks_virtue_foundation_dataset_dais_2026
                     ├── facilities (10,088 rows)
                     ├── india_post_pincode_directory (165,627 rows)
                     └── nfhs_5_district_health_indicators (706 rows)
                                    │
                                    ▼
                     DAB Pipeline Job (manual trigger)
                     ├── Silver (parallel): silver_facilities, silver_pincode_directory,
                     │                      silver_nfhs_health, district_name_mapping
                     └── Gold (sequential): facilities_enriched → trust_scores
                                            → district_desert_scores
                                            → data_quality_report
                                    │
                                    ▼
                     Unity Catalog — workspace.facilitylens
                     ├── facilities_enriched     ← Trust Board, Map, Facility Detail
                     ├── trust_scores            ← Trust Board, Map, Facility Detail, Referral
                     ├── district_desert_scores  ← Desert Analysis
                     ├── data_quality_report     ← Data Readiness
                     └── user_reviews (app-written) ← My Work
                                    │
               ┌────────────────────┼────────────────────┐
               │                    │                     │
               ▼                    ▼                     ▼
        Vector Search         MAS Supervisor         SQL Warehouse
        facilitylens_         mas-ec9865c6-          bbb24d4d4d3c9e07
        facility_index        endpoint               (all app reads)
               │                    │                     │
               └────────────────────┼─────────────────────┘
                                    │
                                    ▼
                     Databricks App (Dash)
                     ├── Trust Board      (Step 1: Find Facilities)
                     ├── Referral Copilot (Step 2: Find Care for a Need)
                     ├── Desert Analysis  (Step 3: View Deserts)
                     ├── Data Readiness   (Step 4: Check Data Quality)
                     ├── My Work          (Step 5: My Plan)
                     ├── Map View         (Geographic overview)
                     └── Facility Detail  (Deep-dive per facility)
```

---

## 5. Data Model

Schema: `workspace.facilitylens`

### trust_scores
Computed trust score for each facility based on 7 weighted dimensions.

| Column | Type | Description |
|--------|------|-------------|
| facility_id | STRING PK | Links to facilities.unique_id |
| overall_score | DOUBLE | 0-100 weighted composite |
| domain_diversity_score | DOUBLE | 0-1, distinct domains in source_urls / 15 |
| completeness_score | DOUBLE | 0-1, 5 key fields populated / 5 |
| claim_specificity_score | DOUBLE | 0-1, AI-classified claim tier |
| digital_activity_score | DOUBLE | 0-1, recency + social presence |
| source_count_score | DOUBLE | 0-1, raw source count / 50 |
| text_quality_score | DOUBLE | 0-1, non-empty arrays + non-boilerplate description |
| cluster_score | DOUBLE | 0-1, entity resolution cluster size |
| consistency_flag | BOOLEAN | True if cross-field anomaly detected |
| n_sources | INT | Raw source count |
| n_distinct_domains | INT | Distinct domains in source_urls |
| n_fields_populated | INT | Out of 5 key fields |
| evidence_summary | STRING | "Sources: N \| Domains: M \| Fields: K/5 [⚠ mismatch]" |

**Scoring formula** (single source of truth):
```
overall_score = 100 * GREATEST(0,
    0.25 * domain_diversity_score
  + 0.20 * completeness_score
  + 0.20 * claim_specificity_score
  + 0.15 * digital_activity_score
  + 0.10 * source_count_score
  + 0.05 * text_quality_score
  + 0.05 * cluster_score
  - (0.15 IF consistency_flag ELSE 0)
)
```

### facilities_enriched
Silver-layer table joining raw facilities with pincode directory and NFHS-5 health data.

| Column | Type | Description |
|--------|------|-------------|
| unique_id | STRING PK | Facility identifier |
| district | STRING | Resolved district from pincode join |
| geo_confidence | STRING | 'matched' / 'ambiguous' / 'unmatched' |
| resolved_district | STRING | Mapping-corrected district name |
| resolved_state_nfhs | STRING | Mapping-corrected state name (NFHS-5 convention) |
| health_burden_index | DOUBLE | (anaemia + diabetes + hypertension) / 300.0 |
| *(all original 49 columns)* | | |

### district_desert_scores
Medical desert scoring per district combining supply and burden.

| Column | Type | Description |
|--------|------|-------------|
| district_name | STRING | From NFHS-5 |
| state_ut | STRING | State/UT |
| facility_count | INT | Facilities mapped to this district |
| avg_trust_score | DOUBLE | Mean trust score of district's facilities |
| health_burden_index | DOUBLE | 0-1, averaged from anaemia/diabetes/hypertension rates |
| facility_supply_index | DOUBLE | min(facility_count/20, 1.0) |
| desert_score | DOUBLE | health_burden_index − facility_supply_index, range −1..+1 |
| desert_tier | STRING | 'Confirmed Desert' / 'Likely Desert' / 'Data Gap' / 'Adequate' |

### data_quality_report
Column-level quality audit (9 rows, one per audited column).

| Column | Type | Description |
|--------|------|-------------|
| column_name | STRING | Target column |
| total_rows | INT | 10,088 |
| sql_null_count | INT | Actual SQL NULLs |
| string_null_count | INT | Literal "null" strings |
| true_missing_count | INT | sql_null_count + string_null_count |
| true_missing_pct | DOUBLE | Percentage truly missing |
| consistency_issues | INT | Cross-field anomaly count |
| recommendation | STRING | Actionable filter guidance |

### user_reviews
Runtime persistence for user actions (app-written, not pipeline-written).

| Column | Type | Description |
|--------|------|-------------|
| review_id | STRING PK | UUID |
| facility_id | STRING FK | Links to facilities.unique_id |
| user_id | STRING | Resolved from Databricks Apps forwarded headers |
| action | STRING | 'note' / 'shortlist' / 'flag' / 'override' |
| value | STRING | Free-text content (note body, override rationale) |
| created_at | TIMESTAMP | Auto-set on insert |

---

## 6. Tab Guide — How Each Page Works

### Step 1 — Trust Board (`/`)

**Purpose**: Browse all 10,088 facilities and see how much evidence supports each one's claims.

**How to use:**
- Type a care need (e.g. "cardiac", "dialysis") or facility name — search runs against name and capability text
- Filter by state using the dropdown
- Filter by confidence tier (High / Medium / Low) using the radio buttons
- Page through results (25 per page) using Prev/Next
- Click ⭐ to shortlist, 🚩 to flag, or → to open full detail

**Data source**: `facilities_enriched LEFT JOIN trust_scores` — server-side pagination with parameterized SQL

**Badges**: Measure *data confidence* (how much evidence was found), not clinical quality.  
Green = score ≥70, 2+ sources, pincode matched. Red = score <40 or 0 sources or unmatched.

---

### Step 2 — Referral Copilot (`/referral`)

**Purpose**: Find the best-fit facilities for a specific care need using semantic search, not keyword matching.

**How to use:**
- Describe a care need in plain language (e.g. "cardiac surgery", "neonatal ICU")
- Optionally pick a state to narrow results
- Click Find — top 5 results are returned with badges, match rationale, and raw capability text
- Use the follow-up box to refine the search (re-runs as a new query)

**Data source**: MAS supervisor endpoint → `fn_referral_search` (60% trust + 40% semantic).  
Falls back to direct Vector Search if MAS is unavailable — ranking note in UI reflects which path was used.

---

### Step 3 — Desert Analysis (`/desert`)

**Purpose**: Identify districts where health burden is high but verified facility supply is low.

**How to use:**
- Loads automatically — no input required
- Top 20 worst districts shown as a horizontal bar chart colored by tier
- Full table below shows all 706 NFHS-5 districts with scores
- Hover over bars for facility count, trust score, and burden/supply breakdown

**Tiers:**
- 🔴 Confirmed Desert — high burden, avg trust score <40 (supply can't be trusted)
- 🟠 Likely Desert — high burden, ≤2 facilities
- ⚫ Data Gap — zero facilities mapped (may mean no data, not no facilities)
- 🟢 Adequate — burden covered by verified supply

**Data source**: `district_desert_scores`. Desert score = `health_burden_index − facility_supply_index`.

---

### Map View (`/map`)

**Purpose**: Geographic overview of facilities colored by confidence tier — see where coverage is clustered and where it's thin.

**How to use:**
- Filter by state using the dropdown
- Toggle tiers on/off with checkboxes
- Hover a marker for name, city, state, score, and source count
- Click a marker for a link to that facility's detail page

**Data source**: `facilities_enriched LEFT JOIN trust_scores` — capped at 5,000 facilities per query.

---

### Step 4 — Data Readiness (`/data-readiness`)

**Purpose**: Understand data quality before making planning decisions. Shows which fields are missing, unreliable, or anomalous.

**Tabs:**
- **Quality Report**: Column quality matrix with progress bars. Headlines (64% missing numberDoctors, 75% capacity, etc.) match the `data_quality_report` table. Hardcoded alert highlights cross-field anomalies (high capacity + 1 doctor).
- **Explore with Genie**: Natural-language SQL explorer via Genie Space iframe. Requires `GENIE_SPACE_ID` env var to be configured — shows placeholder if not set.

**Data source**: `data_quality_report` (9-row column audit). Headline percentages are hardcoded in the layout (consistent with the SQL output).

---

### Step 5 — My Work (`/my-work`)

**Purpose**: Personal planning workspace. Collects all actions taken across the app and lets you export them.

**How to use:**
- Actions appear automatically after shortlisting, flagging, or saving notes anywhere in the app
- Filter by tab: All / Notes / Shortlist / Flagged / Overrides
- Click a facility name to jump back to its detail
- Click 🗑 to delete an action
- Click "Export as CSV" to download your plan

**Data source**: `user_reviews LEFT JOIN facilities_enriched` — keyed by authenticated user identity from Databricks Apps headers. Persists across sessions.

---

### Facility Detail (`/facility/{id}`)

**Purpose**: Full evidence audit for a single facility before making a decision about it.

**How to use:**
- Reached from Trust Board →, Referral result cards, or map click links
- Evidence accordions show the raw source text (Capability, Procedures, Equipment, Description) that the score was built from
- Score breakdown bars show all 7 components with correct weights
- Add a note, shortlist, or flag using the buttons at the bottom

**Data source**: `facilities_enriched LEFT JOIN trust_scores WHERE unique_id = ?`

---

## 7. Key Design Decisions

### 7.1 Uncertainty Communication

Every score, recommendation, or ranking in the app is accompanied by:
1. **Uncertainty badge** (Green/Amber/Red) with tooltip explaining the basis
2. **Raw source text** visible via expandable accordions (capability, procedure, equipment, description)
3. **Evidence summary** string: "Sources: N | Domains: M | Fields: K/5"

Badge rules:
| Badge | Condition |
|-------|-----------|
| Green (High Confidence) | score ≥70 AND n_sources ≥2 AND geo_confidence = 'matched' |
| Amber (Medium) | score 40–69 OR geo_confidence = 'ambiguous' OR n_sources = 1 |
| Red (Low Confidence) | score <40 OR n_sources = 0 OR geo_confidence = 'unmatched' |

### 7.2 Null Handling Strategy

The string `"null"` is treated as missing data everywhere. No value is ever inferred as zero. Universal guard clause:
```sql
WHERE col != 'null' AND TRIM(col) != '' AND col IS NOT NULL
```

### 7.3 Geographic Join Strategy

1. Primary: pincode string join (94.8% coverage)
2. Deduplicate pincodes that map to multiple districts before joining — `geo_confidence='ambiguous'` for fan-out cases
3. Manual district name mapping table recovers ~1,200 facilities lost to naming differences between pincode directory and NFHS-5
4. Facilities with unmatched pincodes remain visible but are flagged Red

### 7.4 Agent Fallback Pattern

The Referral Copilot calls the MAS supervisor. If MAS is unavailable or returns no structured results, it falls back to direct Vector Search REST. The ranking note in the UI updates to reflect which path was used — the 60/40 weighting claim is only shown when MAS responded.

### 7.5 Claim Specificity via AI Functions

`ai_classify()` categorizes combined capability+procedure text into tiers:
- `general_only` → 0.2
- `basic_specialty` → 0.5
- `advanced_specialty` → 0.8
- `surgical_center` → 1.0

### 7.6 Data Pipeline Architecture

8-task DAB job (manual trigger). Silver tasks run in parallel; gold tasks run sequentially:
```
silver_facilities ─┐
silver_pincode_dir ─┤
silver_nfhs_health ─┤→ facilities_enriched → trust_scores → district_desert_scores
district_name_map  ─┘
silver_facilities  ───────────────────────────────────────→ data_quality_report
```

---

## 8. Platform Services Used

| Service | Feature | How Used |
|---------|---------|----------|
| Unity Catalog | Data governance | Source catalog + gold tables at `workspace.facilitylens` |
| SQL Warehouse | Query engine | All app reads via SQL Statements API; 120s TTL cache |
| DAB (Asset Bundle) | CI/CD | Pipeline job + App deployment wired together |
| Vector Search | Semantic search | Delta-sync index on capability/procedure/equipment/description |
| AI Functions | Classification | `ai_classify()` for claim specificity scoring in trust_scores pipeline |
| Agent Bricks MAS | Multi-agent | Supervisor routing NL queries to trust/referral/desert/data_readiness agents |
| Genie Space | NLP SQL | Ad-hoc exploration embedded in Data Readiness tab (requires env var) |
| Databricks Apps | Hosting | Serverless deployment with OAuth user identity forwarding |

---

## 9. Constraints and Non-Goals

**Constraints:**
- Must run on Databricks Free Edition
- Must use the provided hackathon dataset (no external data augmentation)
- Must support non-technical users (no SQL knowledge required)
- Must cite underlying facility text for every claim, score, or ranking
- Must use parameterized queries — never string interpolation in SQL

**Non-goals:**
- Real-time data ingestion (single-point-in-time dataset)
- Mobile-optimized responsive design (desktop-first)
- Historical trend analysis
- Multi-language support

---

## 10. Risk Register

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Pipeline not run — gold tables empty | High | Critical | Check job history before demo; run if needed |
| user_reviews UC table not created | High | High | Create via SQL before demo — DDL block lives in CLAUDE.md §C8 (`workspace.facilitylens_gold.user_reviews`) |
| MAS endpoint wrong request format | Fixed | — | `agents.py` now sends `{"input": [...]}` (was `{"messages": [...]}`) |
| Pincode join fan-out inflates counts | High | High | Deduplicated to FIRST(district) per pincode in silver layer |
| String "null" treated as valid data | High | Critical | Universal guard clause in all queries |
| NFHS-5 suppressed values (*) break aggregation | Medium | Medium | Use only DOUBLE-typed columns |
| Cluster score useless (99% singletons) | High | Low | Weight at 5% only; disclosed in evidence tooltip |
| Genie Space not configured | High | Low | Shows placeholder; demo the Quality Report tab instead |
| numberDoctors=1 is a default, not real | High | Medium | Consistency flag + anomaly disclosure in UI |

---

## 11. Demo Flow (3 minutes)

1. **(0:30)** Open FacilityLens. "Trust-scored intelligence across 10,088 Indian facilities — all 4 tracks."
2. **(0:30)** Trust Board: search "cardiac", show a Red badge (low evidence) vs Green badge (multiple sources). Click → to show raw source text in accordions.
3. **(0:30)** Desert Analysis: highlight top district — high health burden, few verified facilities. Explain the score formula.
4. **(0:30)** Referral Copilot: "Find maternal care in Rajasthan" — top results with badges and capability text.
5. **(0:30)** Data Readiness: "75% of capacity values are missing — here's exactly what that means." Show the column quality matrix.
6. **(0:20)** Save a note on a facility. Switch to My Work — note persists. Export CSV.
