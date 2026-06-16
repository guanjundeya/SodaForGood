# ADR-001: Data Uniqueness & Pattern Verification

**Status**: Complete
**Date**: 2026-06-15
**Prompt**: *"We don't have perfect coverage of every single field. You might want to ensure that unique patterns actually are unique, if they're not, and just overall understand the data before you get too deep."*

---

## Problem

The FDR pipeline (web crawl → GenAI extraction → entity resolution) produces 10,088 India facility records. Before building anything, we need to know: what's real, what's duplicated, what's boilerplate, and what looks like signal but isn't.

---

## What We Found

### 1. Identity: Are Records Unique?

| Check | Result |
|---|---|
| `unique_id` uniqueness | **NOT unique** — 11 duplicate IDs (22 rows) |
| Same name + city + state | **16 groups** (32 rows) are duplicated |
| Same pincode + address_line1 | **15+ groups** — mix of true dupes and co-located clinics |
| Same lat/lon (within 111m) | **7 clusters** with 4+ facilities — mostly distinct, some confirm dupes |
| Entity resolution (cluster_id) | Only caught **22 rows** (11 pairs) — missed 30+ additional duplicates |

**Bottom line**: ~50-60 records are duplicates the pipeline didn't catch. < 1% of dataset.

### 2. Sources: Are "50 Sources" Real?

| Check | Result |
|---|---|
| Source ID sharing | **77% unique** to one facility (good) |
| Source types | 4 types: `overture`, `dynamic`, `constant`, `mongo_facility` |
| Top URL domains | Practo (33K), Facebook (18K), JustDial (16K) dominate |
| Independence | "50 sources" often = 50 sub-records from the same 3 directory aggregators |

**Bottom line**: Source count is inflated. Domain diversity (distinct websites) is the real measure of independent corroboration.

### 3. Free-Text: Is It Unique or Templated?

| Check | Result |
|---|---|
| Capability first-elements | Heavily templated — "Outpatient dental clinic" x174, "24/7 emergency care" x86 |
| Full capability arrays | Only 61 rows share exact full arrays — most have SOME unique content |
| Procedure field | **11% phantom data** — `[]`, `[""]` stored as if populated |
| Equipment naming | **6+ variants** per item (CT scanner, CT Scan, "CT scanner, etc.) |
| Descriptions | **6% non-unique** — top ones are just "Hospital" (40x) or "Clinic" (30x) |
| Chain templates | Hospital chains share identical procedure lists across 3-12 facilities |

**Bottom line**: Text IS mostly unique at the full-array level, but first-elements are boilerplate, 11% of procedures are phantom, and "has text" alone is not a quality signal.

### 4. Cross-Field: Do Things Correlate as Expected?

| Check | Result | Validates Signal? |
|---|---|---|
| More sources → more data? | **Yes** — 3.3x more text at 21-50 sources vs single | Source count correlates with richness |
| Bigger capacity → more equipment? | **Yes** — linear, 3.2x from small to very large | Capacity is a valid size proxy |
| Older → more established? | **Yes** — pre-1990 avg 30.7 sources vs post-2015 avg 20.6 | Age = documentation depth |
| Public vs private? | **Public dominates every metric** — 44% more sources, 85% page-update rate vs 34% | Public = gold standard |
| `affiliated_staff_presence`? | Literally **1 facility** has this = 1 | Useless |
| `custom_logo_presence`? | Literally **1 facility** has this = 1 | Useless |

### 5. Edge Cases: What Does the Floor/Ceiling Look Like?

| Check | Result |
|---|---|
| Worst records (bottom) | **54 rows** with 0 fields — scraping artifacts (markdown, job titles, contact snippets) |
| Overall health | **92% have 8+ fields** — dataset is generally good |
| Junk names | Some have JSON arrays as names, URLs, or paragraph text in `unique_id` |
| Address-in-name | Valid facilities but `name` contains full street address |
| Best records (top) | 12/12 fields, 50 sources — Medanta, Tata Memorial, Fortis |
| `numberDoctors` anomaly | Pipeline default `1` for major hospitals (4000-bed KGMU, 1391-bed Medanta) |

---

## Summary: What's Real vs What Isn't

| Looks like signal | Actually... |
|---|---|
| "50 sources" | 50 sub-records from ~3 aggregator directories |
| "Has procedure field" | 11% are empty arrays disguised as data |
| "Description populated" | 6% are just the word "Hospital" or "Clinic" |
| Capability first-element | Heavily templated boilerplate (top 10 phrases cover 600+ facilities) |
| `cluster_id` multi-member | 99% singletons — effectively no discrimination |
| `affiliated_staff_presence` | One facility in entire dataset has this |
| `numberDoctors = 1` | Pipeline default, not a real count |

| Actually real signal | Why |
|---|---|
| Domain diversity in `source_urls` | Distinct independent websites confirming facility exists |
| Source type diversity | Having overture + dynamic + constant > all one type |
| Text length beyond threshold (> 50 chars) | Separates genuine content from boilerplate labels |
| Procedure array size after filtering empties | Real procedures vs phantom `[]` |
| `operatorTypeId = 'public'` | 85% recency rate, 44% more sources — systematically better data |
| `recency_of_page_update` when present | Strong freshness signal (only 35% populated but meaningful when there) |
| Cross-field consistency | capacity + doctors + equipment all telling same story |

---

## What This Means (for downstream ADRs)

These findings feed into separate design decisions:
- **ADR-002** (planned): Trust score formula design — which signals to weight, how to combine them
- **ADR-003** (planned): Uncertainty communication — how to propagate and display uncertainty to non-technical users
- **ADR-004** (planned): Data cleaning & sync — exclusion filters, surrogate PK, dedup strategy
- **ADR-005** (planned): Medical desert scoring — how to combine NFHS-5 burden with facility supply

---

## Raw Numbers for Reference

- Total records: 10,088
- Junk (exclude): ~70 rows (< 1%)
- Duplicates (flag): ~50-60 rows (< 1%)
- Phantom procedures: 1,083 rows (11%)
- Boilerplate descriptions: ~590 rows (6%)
- Fields populated 8+: 9,283 rows (92%)
- Pincode match rate: 94.8%
- NFHS district match rate: 65% (454/698)
- NFHS districts with zero facilities: 35% (244)
