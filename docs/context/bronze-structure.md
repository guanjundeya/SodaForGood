# Bronze Structure & Column Dictionary

**Last updated:** 2026-06-16
**Generated from:** `scripts/eda_bronze_structure.py` + 100-row sample. Raw findings: `/tmp/bronze_structure_findings.json`.
**Companion to:** `bronze-eda.md` (column-level missingness profile) and `silver-design.md` (the build spec).

This is the structural pass that `bronze-eda.md` couldn't do — JSON parse rates, array element distributions, format resolution for ambiguous columns, cross-contamination, and a per-column dictionary that says **what each column actually means and how silver should treat it**.

---

## Headlines (read first)

1. **`source_ids` is a JSON array, NOT comma-delimited.** 9,972/9,989 (99.8%) parse as `array<string>`; 0 rows match CSV shape. The trust-formula expression `SIZE(SPLIT(source_ids, ','))` happens to return the right count by accident (commas inside the JSON), but **`SIZE(FROM_JSON(source_ids, 'array<string>'))` is the correct expression**. Update silver-design.md §3.3 and CLAUDE.md.
2. **5 distinct source types, not 2.** Earlier docs claimed only `overture` + `dynamic`. Actual counts: `overture` 162k, `dynamic` 83k, `constant` 21k, `mongo_facility` 6k, `mongo_ngo` 1.1k. Worth surfacing in the data-quality narrative — `mongo_*` types come from Virtue Foundation's internal DB, which is a stronger signal than web-scraped types.
3. **JSON parsing is robust at ~99.8% across all array columns.** No need for elaborate fallback logic. `TRY_CAST(FROM_JSON(col, 'array<string>') AS array<string>)` handles everything; failures are rare enough to leave NULL.
4. **Phantom-array rates are higher than `bronze-eda.md` reported once you include `[""]`, `["",""]`, `[null]`:**
   - `equipment` 2,732 / 9,860 = **27.7%** phantom (bronze-eda said 21.6%)
   - `procedure` 1,089 / 9,940 = **11.0%** phantom (matches data-analysis.md)
   - `capability` 34 / 9,963 = 0.3%
   - `affiliationTypeIds` 10/1,242 = 0.8% — but coverage itself is 12.4%, so the column is decoration anyway
5. **Domain diversity is the right signal at the right cap.** Per facility: median 5 distinct domains, p75=9, p90=15, max=50. Only 998 facilities (10%) reach the 15-cap; 183 (1.8%) have just 1 domain. The trust-formula cap of 15 is well-calibrated.
6. **Authoritative sources exist on 12% of facilities.** 958 with `.gov.in`/`.nic.in`, 245 with PubMed, 397 with Wikipedia, 1,236 with any. Real signal, worth the 5% trust weight.
7. **`coordinates` JSON agrees with lat/lon DOUBLE columns 99.99% of the time** (9,970 of 9,971 parsed rows agree). Safe to drop the JSON column at silver — lat/lon are authoritative.
8. **`websites` is mis-named — it's a list of pages *mentioning* the facility, not facility-owned URLs.** Heavy overlap with `source_urls` content. Use `officialWebsite` for the facility's own URL.
9. **Cross-contamination is small but real.** `facilityTypeId` 12 corrupted, `operatorTypeId` 9, `unique_id` non-UUID 88, `name` JSON-shaped 10, pincode non-conforming 250 (mostly embedded spaces like `"637 408"`). Total ~370 rows need defensive parsing.
10. **`yearEstablished` has 18 too-old rows (year 0 / pre-1850), 0 future-dated.** Range-clamp at silver, don't trust min=`0`.
11. **`capacity` has a 200,000-bed outlier and 13 zeros.** Use `TRY_CAST` and clamp to a reasonable range (e.g., 0–10,000 beds) before any aggregate.
12. **NFHS-5 has 51 STRING + 58 DOUBLE indicator columns.** STRING columns hide 4,125 `*` (suppressed) cells and 5,073 `(...)` paren-estimated cells. Drop all STRING indicators at silver; keep only the 8–10 DOUBLE columns we actually score against.

---

## Cross-cutting findings

### JSON-array column parse rates

| Column | Non-empty rows | Parses as `array<string>` | Phantom (`[]`/`[""]`/etc.) | Median elements | Top-1 element |
|---|---:|---:|---:|---:|---|
| `capability` | 9,966 | 9,963 (99.97%) | 34 (0.3%) | 19 | `nabh accredited` (663) |
| `procedure` | 9,942 | 9,940 (99.98%) | 1,089 (11.0%) | 11 | `dental implants` (765) |
| `equipment` | 9,863 | 9,860 (99.97%) | 2,732 (27.7%) | 3 | `ct scanner` (709) |
| `specialties` | 9,972 | 9,970 (99.98%) | 0 | 24 | `internalMedicine` (68k) |
| `source_types` | 10,010 | 9,972 (99.62%) | 0 | 23 | `overture` (162k) |
| `source_urls` | 9,970 | 9,970 (100%) | 0 | 10 | `https://www.medicineindia.org/...` (80) |
| `source_ids` | 10,001 | 9,972 (99.71%) | 703 (`[]`) | 17 | (UUIDs, no skew) |
| `phone_numbers` | 9,748 | 9,741 (99.93%) | 1 | 7 | `+919693969347` (708) |
| `websites` | 10,027 | 10,007 (99.80%) | 1 | 12 | `indiraivf.in` (139) |
| `affiliationTypeIds` | 1,249 | 1,242 (99.44%) | 10 | 2 | `government` (3,342) |

**Implication:** parse with `TRY_CAST(FROM_JSON(col, 'array<string>') AS array<string>)`, then `FILTER(arr, x -> x IS NOT NULL AND TRIM(x) <> '')` to strip empty elements. Both ops are cheap and the 0.02–0.6% parse-failure rate is acceptable as silent NULL.

### `source_ids` format — RESOLVED

| Shape | Rows |
|---|---:|
| Looks JSON array (`[%]`) | 9,972 (98.85%) |
| `[]` (empty JSON) | 703 (6.97%) |
| Looks CSV (`%,%` and not `[`) | **0** |
| Single token (no `,`, no `[`) | 29 (0.29%) |
| Missing | 87 (0.86%) |
| Parses as `array<string>` | 9,972 (98.85%) |

**Verdict:** `source_ids` is a JSON array of strings. The CLAUDE.md / silver-design.md expression `SIZE(SPLIT(source_ids, ','))` is wrong on principle but happens to produce equal numbers (`avg_split_csv=22.69`, `avg_size_json=22.69`) because the JSON internals contain commas. Replace with `SIZE(FROM_JSON(source_ids, 'array<string>'))`.

### Domain distribution from `source_urls`

Per-facility distinct domains:
| Stat | Value |
|---|---:|
| Facilities with parseable URLs | 9,970 |
| Avg distinct domains | 7.06 |
| p25 / median / p75 / p90 | 3 / 5 / 9 / 15 |
| Max | 50 |
| Only 1 domain (low diversity) | 183 (1.8%) |
| ≥5 domains | 5,855 (59%) |
| ≥10 domains | 2,290 (23%) |
| **≥15 domains (saturates the formula cap)** | 998 (10%) |

**Top 10 domains:** `practo.com` 33k, `facebook.com` 18k, `justdial.com` 16k, `medindia.net` 5k, `onefivenine.com` 4k, `proptiger.com` 2.5k, `hexahealth.com` 2.5k, `mappls.com` 1.9k, `docindia.org` 1.4k, `linkedin.com` 1.3k. **The "50 sources" inflation is real** — 60% of all source mentions come from 5 directory aggregators.

**Authoritative source presence** (used by trust formula `authoritative_source_bonus`):
- `.gov.in` or `.nic.in`: 958 facilities (9.6%)
- `pmc.ncbi.nlm.nih.gov`: 245 (2.5%)
- `wikipedia.org`: 397 (4.0%)
- **Any of the above**: 1,236 (12.4%)

The bonus is meaningful but rare — 12% is the right "earn it" rate for a 5% trust weight.

### Cross-contamination and outliers

| Issue | Count | Notes |
|---|---:|---|
| `facilityTypeId` looks corrupted (URL/JSON/long) | 12 | data-analysis said 19; closer look shows ~12 |
| `operatorTypeId` looks corrupted | 9 | |
| `unique_id` is not a UUID-shape | 88 | These are the rows with paragraph text in the ID field |
| `name` starts with `[` or `{` | 10 | JSON arrays of specialties leaked into `name` |
| `address_line1` is a URL | 0 | Clean |
| `address_zipOrPostcode` non-conforming (not 6 digits) | 250 | Mostly embedded spaces (`"637 408"`); `REGEXP_REPLACE('\\s', '')` recovers most |
| `yearEstablished` < 1850 (and ≠ NULL) | 18 | Includes year `0` |
| `yearEstablished` > 2026 | 0 | |
| `capacity` parseable but absurd (max 200,000) | 1 | Clamp to 0–10,000 at silver |
| `capacity` = 0 | 13 | Treat as missing, not zero |
| `capacity ≥ 200 AND numberDoctors ∈ [1,3]` | **68** | The consistency-flag condition. data-analysis said ~15; structural pass says 68 — much bigger demo number for T4 |
| `recency_of_page_update` ISO date format | 3,532 | |
| `recency_of_page_update` other format | 14 | Mostly month-only or year-only |

### NFHS-5 column types

| Type | Cols |
|---|---:|
| STRING indicator (drop at silver) | 51 |
| DOUBLE indicator (use these) | 58 |
| Identity (`district_name`, `state_ut`) | 2 |

**Suppression hotspots in STRING columns** (rows with literal `*`):
- `non_breastfeeding_child_6_23m_*`: 643 (91%)
- `child_6_8m_solid_food_breastmilk_*`: 642 (91%)
- `children_with_diarrhoea_2wk_*` (3 cols): 492 each (70%)
- `children_born_at_home_*`: 422 (60%)
- `child_u6m_exclusively_breastfed_*`: 261 (37%)

These are pediatric outcomes where many districts had <25 surveyed children — NFHS suppresses the result. **Don't try to recover them.**

---

## `facilities` — 51 columns (the foundation table)

For each column: what it is, how to use, and silver disposition. Sorted to mirror the bronze schema order.

### Identity & provenance

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `unique_id` | UUID-shaped string assigned by the FDR pipeline after entity resolution. **Has 11 duplicate keys**, 88 rows are non-UUID-shaped. | 100% | **KEEP** but generate `facility_pk = MD5(unique_id || '|' || name || '|' || zip)` as the real PK. Don't trust uniqueness. |
| `source_types` | JSON array of source type per source mention. Values: `overture` (Overture Maps), `dynamic` (web scrape), `constant` (static registry), `mongo_facility`/`mongo_ngo` (Virtue Foundation internal DB). | 99.2% | **KEEP** — diversity here is a weak trust signal. Parse to `source_types_clean array<string>`. |
| `source_ids` | JSON array of opaque source-record IDs. | 99.1% | **KEEP** — derive `n_sources = SIZE(FROM_JSON(...))` (NOT `SPLIT(',')` — see headline #1). |
| `source_content_id` | Internal pipeline content ID. Mirrors `content_table_id` for most rows. | 99.3% | **DROP** — internal identifier, no analytical value. |
| `name` | The resolved facility name. **10 rows are JSON-array-shaped** (specialties leaked here); a few have address fragments embedded. | 99.4% | **KEEP** — `TRIM`, filter `LIKE '[%'` and `LIKE '{%'`. Use as the primary display label. |
| `organization_type` | Constant `'facility'` (10,000/10,088). | 99.4% | **DROP** — zero discrimination. |
| `content_table_id` | Internal pipeline ID. | 99.4% | **DROP**. |
| `source` | 99% `'kie'`, otherwise NULL. | 100% | **DROP**. |
| `cluster_id` | Entity-resolution cluster ID. **9,948 of 9,959 are singletons.** | 98.8% | **DROP** — dead signal (data-analysis §11 confirms; ADR-001). |

### Contact

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `phone_numbers` | JSON array of phone numbers. Top-1 number `+919693969347` appears 708 times (probably a directory aggregator's contact). | 96.6% | **KEEP** — parse to `phone_numbers_clean array<string>`, dedupe per-row. UI display only. |
| `officialPhone` | The "primary" phone (just first/most-frequent from the array, by inspection). | 94.4% | **KEEP** — use for facility-detail UI. |
| `email` | Single email string (1,461 are `[email protected]` — corrupt). | 84.9% | **KEEP**, but filter the obvious sentinel `[email protected]`. |
| `websites` | JSON array of pages *mentioning* the facility — NOT facility-owned URLs. Heavy overlap with `source_urls`. | 99.4% | **DROP** at silver. Mis-named source-page list; redundant with `source_urls`. |
| `officialWebsite` | The facility's primary URL (e.g., `apollohospitals.com`). | 83.5% | **KEEP** — facility-detail UI. |
| `facebookLink` | Direct Facebook URL (~98% well-formed). 5 rows contain literal `'true'`. | 98.1% | **KEEP** if not in (`true`, `false`); display only. |

### Location

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `address_line1` | First address line, free text (e.g., `"Main Road"`). | 99.3% | **KEEP** — display in UI. No URL contamination. |
| `address_line2` | Second line. | 97.2% | **KEEP** — display only. |
| `address_line3` | Third line, often duplicates city or pincode. | 69.8% | **KEEP** but de-prioritize in UI. |
| `address_city` | City name. 1,643 distinct values (more than India's actual cities — has variants). | 99.4% | **KEEP** — `TRIM`. Filter for UI dropdowns. |
| `address_stateOrRegion` | State name as the FDR pipeline saw it. 254 distinct values (more than India's 36 states+UTs — has typos/variants). | 99.4% | **KEEP** but compare against `pincode_state` (from pincode lookup) for cross-validation. |
| `address_zipOrPostcode` | 6-digit pincode. **250 rows are non-conforming** (embedded spaces like `"637 408"`). | 99.3% | **KEEP** — apply `REGEXP_REPLACE(col, '\\s', '')` before joining to pincode lookup. |
| `address_country` | Constant `'India'`. | 99.4% | **DROP**. |
| `address_countryCode` | Constant `'IN'`. | 99.4% | **DROP**. |
| `countries` | 99.7% missing. | 0.3% | **DROP**. |
| `coordinates` | JSON object: `{"coordinates":[lon,lat],"type":"Point"}`. **99.99% agrees with the lat/lon DOUBLE columns.** | 98.8% | **DROP** — redundant with lat/lon. |
| `latitude` | DOUBLE. ~118 NULL. **6 rows outside India bounds** (lat outside 8–37). | 98.8% | **KEEP** — clamp to India bounds via `is_in_india_bounds` flag, don't drop. |
| `longitude` | DOUBLE. Same shape as latitude. | 98.8% | **KEEP**. |

### Facility profile

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `facilityTypeId` | Classification: `hospital` (56%), `clinic` (37%), `dentist` (5%), 12 corrupted, others rare. | 98.8% | **KEEP** but whitelist to `{hospital, clinic, dentist}` else NULL. Primary UI filter. |
| `operatorTypeId` | Ownership: `private` 88%, `public` 5%, `unknown` 7%, 9 corrupted. | 92.5% | **KEEP** with whitelist. Drives `operator_bonus` in trust formula. |
| `affiliationTypeIds` | JSON array of affiliations (`government`, `academic`, `philanthropy-legacy`, `faith-tradition`, `community`). | **12.4%** | **KEEP** — cheap to compute, useful for niche filtering. Don't surface as a primary attribute given the missing rate. |
| `yearEstablished` | Founding year. **18 rows are <1850 (incl. year 0); 0 future-dated.** | 47.6% | **KEEP** — `TRY_CAST INT`, range-clamp `BETWEEN 1850 AND 2026` else NULL. Use as digital-presence-context, not primary. |
| `numberDoctors` | Doctor count. **Top value `1` (1,195 rows) is often a pipeline default.** | 36.0% | **KEEP** but treat with caveat. Power the consistency flag, not direct ranking. |
| `capacity` | Bed count. **Max 200,000 (bogus); 13 zeros.** | 25.0% | **KEEP** — `TRY_CAST INT`, clamp to `BETWEEN 1 AND 10000` else NULL. |
| `area` | 98.7% missing. | 1.3% | **DROP**. |
| `specialties` | JSON array of specialty enum values (lowercased camelCase, e.g., `internalMedicine`, `dentistry`). Average 28 elements per row. | 98.9% | **KEEP** — parse to `specialties_clean array<string>`. Use for VS index supplement and faceted filter. |
| `acceptsVolunteers` | 99.6% missing. | 0.4% | **DROP**. |

### Free-text claims (the trust signal)

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `description` | GenAI-generated prose summary. **40 rows are just `"Hospital"`; 30+ are templated.** Length distribution skewed right. | 99.2% | **KEEP** — primary text for VS embedding. Filter description-length > 50 chars when using as `text_specificity_score` input. |
| `procedure` | JSON array of claimed procedures. **11% phantom** (`[]` / `[""]`). Top elements: dental procedures dominate (the dataset is dentist-heavy). | 98.6% | **KEEP** — parse + filter empty elements → `procedure_clean`. Ignore the column entirely if `procedure_clean` is empty. |
| `equipment` | JSON array of claimed equipment. **27.7% phantom.** Naming is chaotic (`ct scanner` 709 vs `CT scanner` vs `CT Scan`). | 97.8% | **KEEP** — parse + filter empty + `LOWER(TRIM())` per element → `equipment_clean`. Normalization is a separate problem; raw is fine for VS recall. |
| `capability` | JSON array of claimed capabilities. **0.3% phantom.** Top elements are boilerplate (`nabh accredited`, `24/7 emergency care`). | 98.8% | **KEEP** — parse + filter → `capability_clean`. The richest free-text field. |

### Engagement & digital activity

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `recency_of_page_update` | ISO date string of most recent page update found. **3,532 rows are well-formed ISO; 14 are odd formats.** | 35.2% | **KEEP** — `TRY_CAST DATE`, ignore non-ISO rows. Strong freshness signal when present. |
| `distinct_social_media_presence_count` | INT-shaped string. Has float lat/lon leaked in 2 rows. | 98.8% | **KEEP** — `TRY_CAST INT`. Powers `digital_activity_score`. |
| `affiliated_staff_presence` | Boolean-string. **9,260 are `true`** — almost no discrimination. | 98.7% | **DROP** — no signal. |
| `custom_logo_presence` | Boolean-string. **8,611 are `true`** — also constant-ish. | 95.3% | **DROP** — no signal. |
| `number_of_facts_about_the_organization` | Tiny INT. 72.7% missing. | 27.3% | **DROP** — sparse and weak. |
| `post_metrics_most_recent_social_media_post_date` | ISO-style date string. | 48.9% | **DROP** — `recency_of_page_update` covers this; carrying both adds noise. |
| `post_metrics_post_count` | INT-string. | 37.5% | **DROP**. |
| `engagement_metrics_n_followers` | INT-string. **Strong correlation with facility size and age** per data-analysis §7. | 88.1% | **KEEP** — `TRY_CAST INT`. Component of `digital_activity_score`. |
| `engagement_metrics_n_likes` | INT-string. | 77.3% | **DROP** — followers is the better signal; likes adds noise. |
| `engagement_metrics_n_engagements` | INT-string. | 48.5% | **DROP**. |

### Source URLs (the load-bearing trust input)

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `source_urls` | JSON array of every URL where the facility was mentioned across the FDR crawl. **Median 10 URLs, max 50 (capped).** Median distinct domain count per facility is 5. | 98.8% | **KEEP** — derive `n_distinct_domains`, `has_authoritative_source`. Don't drop after derivation; useful for the cited-evidence accordion in the UI. |

---

## `india_post_pincode_directory` — 11 columns

| Column | What it is | Coverage | Silver action |
|---|---|---:|---|
| `pincode` | 6-digit BIGINT. **19,586 distinct pincodes** across 165k post offices. | 100% | **KEEP** — join key. Cast to STRING when joining facilities. |
| `district` | District name. **750 distinct.** No leading/trailing whitespace (verified). | 100% | **KEEP** — the bridge to NFHS-5. |
| `statename` | State/UT name (uppercased). 37 distinct. | 100% | **KEEP** — apply state normalization (silver-design §5.2). |
| `officename` | Specific post office name. 145k distinct. | 100% | **DROP** — irrelevant for healthcare analysis. |
| `officetype` | `BO` (Branch), `SO` (Sub), `HO` (Head). | 100% | **DROP**. |
| `delivery` | `Delivery` / `Non-Delivery`. | 100% | **DROP**. |
| `circlename` | India Post administrative hierarchy. | 100% | **DROP**. |
| `regionname` | Same. | 100% | **DROP**. |
| `divisionname` | Same. | 100% | **DROP**. |
| `latitude` | STRING. **12,009 are `'NA'`; max parseable value is 233 million** (clearly bogus). | 100% (incl. `NA`) | **DROP** — facilities have their own lat/lon DOUBLE; no need for a fallback. |
| `longitude` | STRING. Same issues. | 100% | **DROP**. |

---

## `nfhs_5_district_health_indicators` — 109 columns

Two categories:

### Identity (always keep)

| Column | What it is | Silver action |
|---|---|---|
| `district_name` | District identifier. Watch trailing spaces in some rows; we already TRIM in silver-design §6. | **KEEP** — join key. |
| `state_ut` | State name as NFHS-5 spells it (e.g., `MAHARASTRA` typo, `NCT OF DELHI`). | **KEEP** — used after state normalization. |

### DOUBLE indicators we score against (keep ~10)

These are the only ones we use for the desert burden index. See silver-design §6 for the slim selection. Pick the 8–10 most actionable; everything else is decoration.

| Column | Use |
|---|---|
| `households_surveyed` | Sample-size confidence weight |
| `all_w15_49_who_are_anaemic_pct` | Anaemia burden |
| `w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct` | Diabetes burden |
| `w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct` | Hypertension burden |
| `institutional_birth_5y_pct` | Inverse: low = maternal-care need |
| `fp_unmet_total_cm_w15_49_7_pct` | Family-planning gap |
| `women_age_30_49_years_ever_undergone_a_cervical_screen_pct` | Inverse: low = screening gap |
| `hh_member_covered_health_insurance_pct` | Context |
| `women_age_15_49_who_are_literate_pct` | Context (proxy for socioeconomic burden) |

### DOUBLE indicators we don't currently use (~48)

Things like `hh_electricity_pct`, `population_below_age_15_years_pct`, vaccine-coverage doubles. Available if a track wants them later. Don't pre-include in silver to keep `nfhs_district` slim.

### STRING indicators (51 columns — DROP all)

These are NFHS columns that contain `*` (suppressed for sample <25) or `(n)` (estimated) markers in some rows, forcing the whole column to STRING.

- 4,125 cells across all string cols are literal `*`
- 5,073 cells contain `(...)` paren-estimates
- Top suppression columns (>100 `*` cells) are all pediatric/breastfeeding/diarrhoea outcomes
- A future track that needs these can re-derive a `_pct DOUBLE` column with `TRY_CAST(REGEXP_REPLACE(col, '[\\*\\(\\)]', '') AS DOUBLE)` — but treat with low confidence

**Silver action:** drop all 51 STRING indicator columns. `silver-design.md` §6 already does this.

---

## What this changes in `silver-design.md`

Three concrete updates needed (Task #7):

1. **`n_sources` derivation:** replace `SIZE(SPLIT(source_ids, ','))` → `SIZE(FROM_JSON(source_ids, 'array<string>'))`. CLAUDE.md §"Critical data quirks" item #4 says comma-delimited; **that's wrong**. Fix both places.

2. **Consistency-flag count is 68, not ~15.** silver-design §1 cites `~15`. Update to `~68`. T4 demo gets a bigger headline number; the threshold itself (`capacity ≥ 200 AND numberDoctors BETWEEN 1 AND 3`) doesn't change.

3. **Drop additions:** silver-design §3.1 already drops 15 cols. Add to the drop list:
   - `websites` (mis-named, redundant with `source_urls`)
   - `engagement_metrics_n_likes`, `engagement_metrics_n_engagements` (already mentioned but not in the table)
   - `post_metrics_most_recent_social_media_post_date`, `post_metrics_post_count` (`recency_of_page_update` covers freshness; redundant)

4. **Source-types diversity is real:** 5 distinct types across the corpus. Worth a small derived `source_type_diversity` flag (`TRUE` if >1 distinct type after parsing) for the trust narrative, even though the formula doesn't currently use it. Optional, not load-bearing.

---

## Pipeline confidence summary

| Concern | Verdict |
|---|---|
| Will `FROM_JSON` parsing leave silent gaps? | No — 99.7%+ parse rate across all array columns. |
| Is the trust formula's `domain_diversity` cap of 15 well-set? | Yes — 10% of facilities saturate, 60% are above the median of 5. The cap discriminates. |
| Are the trust signals `has_authoritative_source` and `consistency_flag` rare enough to be meaningful? | Yes — 12.4% authoritative, 0.7% consistency-flagged. Both earn their weight. |
| Is the geo join (pincode → district → NFHS) blocking? | No — 90% pincode match, 80% NFHS match raw, ~88% with the district-name mapping. |
| Are there silent format mismatches still lurking? | One — `source_ids` JSON-vs-CSV. Resolved here. |
| Should we worry about `equipment` 27.7% phantom rate? | Yes for T1 text scoring (filter empties), no for T3 VS recall (the 72% non-phantom is plenty). |
