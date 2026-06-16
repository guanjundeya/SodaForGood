> **ARCHIVED — 2026-06-16.** Superseded by [`silver-design.md`](silver-design.md) for design decisions, drop-list, derivations, and the canonical trust formula. The coverage stats in §5–8 below were measured on the raw catalog before junk filtering and are stale; use `bronze-eda.md` for column-level numbers and `silver-design.md` for join coverage. Kept here for the qualitative narrative (free-text patterns §6, source provenance §5) which is still useful background reading.

---

# Data Analysis: Virtue Foundation Healthcare Facility Dataset

**Catalog**: `databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset`
**Warehouse**: `bbb24d4d4d3c9e07` (Serverless Starter Warehouse)
**Analysis date**: 2026-06-15

---

## 1. Dataset Overview

| Table | Rows | Columns | Purpose |
|---|---|---|---|
| `facilities` | 10,088 | 51 (49 STRING + 2 DOUBLE) | Core healthcare facility records |
| `india_post_pincode_directory` | 165,627 | 11 | Pincode → district/state geographic lookup |
| `nfhs_5_district_health_indicators` | 706 | 109 | District-level health burden (NFHS-5 survey) |

---

## 1.1 Table Semantic Meanings & How to Use Them

### `facilities` — What Each Healthcare Facility Claims to Be

**What it represents**: Each row is a **single healthcare facility** in India (hospital, clinic, dentist, pharmacy) as resolved by the Foundational Data Refresh (FDR) pipeline. The pipeline crawls the open web (Overture Maps, Bright Data), uses GenAI to extract structured data from unstructured pages, then applies entity resolution to merge duplicate references into one record.

**Key semantic groups**:

| Column Group | What It Means | How to Use |
|---|---|---|
| `unique_id` | Pipeline-assigned identifier after entity resolution. NOT guaranteed unique (11 dupes exist). | Generate surrogate PK. Don't use as-is for joins. |
| `name` | The resolved facility name. May contain address fragments or JSON artifacts in ~1% of records. | Display in UI. Normalize with `TRIM()`. Filter `name NOT LIKE '[%'`. |
| `facilityTypeId` | Classification: `hospital` (56%), `clinic` (37%), `dentist` (5%). | Primary filter in app UI. Only trust whitelist values. |
| `operatorTypeId` | Ownership: `private` (88%), `public` (5%), `unknown` (7%). | Public facilities have better data — use as trust signal. |
| `source_ids` | Comma-delimited list of source references that confirmed this facility exists. | Count for provenance signal. More sources = better corroborated. |
| `source_types` | JSON array of source type per source: `overture` (open map data), `dynamic` (web scraped), `constant` (static registry), `mongo_facility` (internal DB). | Check diversity — having multiple types = stronger evidence. |
| `source_urls` | JSON array of actual URLs where this facility was found. | Extract domains for **domain diversity** score (strongest trust signal). |
| `capability` | JSON array of **claimed capabilities** extracted by GenAI from web pages. | These are CLAIMS, not verified facts. Display with uncertainty. Examples: "Cardiac surgery", "24/7 emergency care", "NABH accredited". |
| `procedure` | JSON array of **procedures the facility claims to offer**. | Same as capability — unverified claims. 11% are phantom (`[]` or `[""]`). |
| `equipment` | JSON array of **equipment reportedly available**. | Useful for specialist matching. Naming is inconsistent — normalize before comparing. |
| `description` | GenAI-generated summary of the facility from web sources. | Display as context. 6% are boilerplate ("Hospital", "Clinic"). |
| `numberDoctors` | Reported doctor count. **Highly unreliable** — `1` is often a pipeline default for major hospitals. | Display with caveat. Flag if `capacity > 200 AND doctors <= 3`. |
| `capacity` | Reported bed count. Only 25% of facilities have this. | Useful when present. Correlates well with facility size and richness. |
| `yearEstablished` | Year the facility was founded. 48% populated. | Older facilities tend to have more sources and better data. |
| `latitude` / `longitude` | Geocoordinates (DOUBLE). 99% populated, 6 outliers outside India bounds. | Map display. Filter `WHERE lat BETWEEN 6.5 AND 37.5 AND lon BETWEEN 68 AND 97.5`. |
| `recency_of_page_update` | Date string of most recent web page update found for this facility. Only 35% populated. | Strong freshness signal when present (85% of public facilities have it, only 34% of private). |
| `engagement_metrics_*` | Social media follower/like/engagement counts from Facebook and other platforms. | Supplementary trust signal. Older/larger facilities have more followers. |
| `cluster_id` | Entity resolution cluster. 99% are singletons — the field carries almost no signal. | Ignore for scoring. Only 22 facilities are in multi-member clusters. |

**How to use this table**:
- **Trust scoring**: Combine source provenance (domain diversity, source count) + completeness + text quality + consistency checks
- **Search & browse**: Filter by state, city, facility type; full-text search on name and capability
- **Facility detail view**: Show all claims (capability, procedure, equipment) AS CITED TEXT with uncertainty badges
- **Anomaly detection**: Flag consistency mismatches, boilerplate-only records, suspected duplicates

---

### `india_post_pincode_directory` — Geographic Resolution Layer

**What it represents**: India Post's official directory of all post offices in India. Each row is a **single post office** (not a pincode) — multiple post offices share the same pincode, which is why one pincode can map to multiple districts.

**Key columns**:

| Column | What It Means | How to Use |
|---|---|---|
| `pincode` (BIGINT) | 6-digit Indian postal code. 19,586 distinct values. | Join key to facilities: `CAST(pincode AS STRING) = f.address_zipOrPostcode` |
| `district` | Administrative district the post office belongs to. 750 distinct. | **The bridge** between facilities and NFHS-5 health data. |
| `statename` | State/UT name. 37 distinct. | Secondary geographic grouping. |
| `officename` | Name of the specific post office (e.g., "Kothimir B.O"). | Not needed for our use case. |
| `officetype` | Type: BO (Branch), SO (Sub), HO (Head). | Not needed. |
| `circlename` / `regionname` / `divisionname` | India Post's internal administrative hierarchy. | Not needed for healthcare analysis. |
| `latitude` / `longitude` (STRING) | Post office coordinates. Some are `"NA"`. | Could be used as fallback for facilities without coords (low priority). |

**How to use this table**:
- **Primary purpose**: Resolve facility pincode → district name for joining to NFHS-5 health data
- **Join pattern**: `GROUP BY pincode` first (deduplicate to one district per pincode using `FIRST(TRIM(district))`), then LEFT JOIN to facilities on `address_zipOrPostcode`
- **Coverage**: 94.8% of facilities match (9,568 / 10,088)
- **Gotcha**: 7.5% of pincodes are ambiguous (map to 2+ districts) — flag these as `geo_confidence = 'ambiguous'`

---

### `nfhs_5_district_health_indicators` — Population Health Burden

**What it represents**: Results from India's **National Family Health Survey (NFHS-5, 2019-2021)** — a nationally representative household survey covering 600,000+ households across all districts. Each row is a **single district** with 100+ health indicators from interviews with women (15-49) and men (15-54).

**This table answers**: "How sick is the population in each district?" — which, combined with facility data, reveals **medical deserts** (high burden + low/untrusted facility supply).

**Key column groups**:

| Group | Example Columns | What They Measure | How to Use |
|---|---|---|---|
| **Geography** | `district_name`, `state_ut` | District and state identity | Join to facilities via pincode directory. Always `TRIM()` — has trailing spaces. |
| **Survey size** | `households_surveyed`, `women_15_49_interviewed` | Sample size (larger = more reliable) | Use as confidence weight — districts with 100 households are less reliable than 1000. |
| **Anaemia** | `all_w15_49_who_are_anaemic_pct` (DOUBLE) | % of women 15-49 who are anaemic | Core health burden indicator. Range: 19-92%. Higher = more need. |
| **Diabetes (NCD)** | `w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct` (DOUBLE) | % with high blood sugar | NCD burden. Range: 3-30%. Higher = more specialist need. |
| **Hypertension** | `w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct` (DOUBLE) | % with high blood pressure | NCD burden. Range: 10-40%. |
| **Maternal** | `institutional_birth_5y_pct` (DOUBLE) | % of births in a health facility | **Inverse signal**: low = more need for maternal care facilities. Range: 25-100%. |
| **Family planning** | `fp_unmet_total_cm_w15_49_7_pct` (DOUBLE) | % with unmet family planning need | Gap indicator. Range: 2-25%. |
| **Cancer screening** | `women_age_30_49_years_ever_undergone_a_cervical_screen_pct` (DOUBLE) | % ever screened for cervical cancer | **Inverse signal**: low = more screening gap. Range: 0-30%. |
| **Child nutrition** | `child_u5_who_are_stunted_height_for_age_18_pct` (STRING!) | % of children stunted | STRING type — contains `*` and `(n)` suppressed values. Cannot aggregate directly. |
| **Tobacco/Alcohol** | `m15_plus_who_use_any_kind_of_tobacco_pct` (DOUBLE) | % of men using tobacco | Risk factor. Adds context but less directly actionable. |

**How to use this table**:
- **Medical desert scoring**: Combine health burden (anaemia + diabetes + hypertension) with facility supply (count + trust score) per district. `desert_score = burden - supply`.
- **Need-type matching**: Districts with high diabetes need endocrinology facilities; high anaemia needs maternal health; low institutional birth needs obstetric capacity.
- **App UI**: Show district health context alongside facility data — "This district has 75% anaemia prevalence and only 3 verified facilities."
- **ONLY use DOUBLE columns for computation** — STRING columns contain asterisks (`*` = suppressed) and parenthesized estimates `(29.5)` that break numeric operations.

**Join strategy**:
```
facilities → (pincode) → india_post_pincode_directory → (district) → nfhs_5_district_health_indicators
```
Coverage: 94.8% of facilities get a district, 65% of NFHS districts get at least one facility.

---

### How the Three Tables Connect (The Full Picture)

```
┌─────────────────────┐         ┌──────────────────────────┐         ┌─────────────────────────────┐
│     facilities      │         │  india_post_pincode_dir   │         │  nfhs_5_district_health     │
│   (10,088 rows)     │         │    (165,627 rows)         │         │     (706 rows)              │
│                     │         │                          │         │                             │
│ address_zipOrPostcode├────────►│ pincode (BIGINT)          │         │                             │
│                     │   JOIN  │ district ─────────────────┼────────►│ district_name               │
│                     │         │ statename                │   JOIN  │ state_ut                    │
│                     │         │                          │         │                             │
│ WHAT: facility      │         │ WHERE: geographic        │         │ WHO: population health      │
│ claims & evidence   │         │ resolution bridge        │         │ burden by district          │
└─────────────────────┘         └──────────────────────────┘         └─────────────────────────────┘

QUESTION EACH TABLE ANSWERS:
• facilities:     "What does this facility claim it can do, and how well-supported is that claim?"
• pincode_dir:    "What district is this facility in?"  
• nfhs_5:         "How badly does that district need healthcare?"

COMBINED INSIGHT:
"This district has high diabetes (25%) but only 2 facilities with trusted cardiac capability → MEDICAL DESERT"
```

---

## 2. Facilities Table — Schema

All columns are **STRING** except `latitude` (DOUBLE) and `longitude` (DOUBLE).

| Group | Columns |
|---|---|
| **Identity** | `unique_id`, `name`, `organization_type`, `source_types`, `source_ids`, `source_content_id`, `source_urls`, `source`, `content_table_id` |
| **Contact** | `phone_numbers`, `officialPhone`, `email`, `websites`, `officialWebsite`, `facebookLink` |
| **Location** | `address_line1/2/3`, `address_city`, `address_stateOrRegion`, `address_zipOrPostcode`, `address_country`, `address_countryCode`, `countries`, `coordinates`, `latitude`, `longitude` |
| **Facility profile** | `facilityTypeId`, `operatorTypeId`, `affiliationTypeIds`, `yearEstablished`, `numberDoctors`, `capacity`, `area`, `specialties`, `acceptsVolunteers` |
| **Free-text claims** | `description`, `procedure`, `equipment`, `capability` |
| **Engagement/digital** | `recency_of_page_update`, `distinct_social_media_presence_count`, `affiliated_staff_presence`, `custom_logo_presence`, `number_of_facts_about_the_organization`, `post_metrics_*`, `engagement_metrics_*` |
| **Entity resolution** | `cluster_id` |

---

## 3. Critical Data Quality Issues

### 3.1 String "null" — THE #1 GOTCHA

Missing values are stored as the **literal string `"null"`**, NOT SQL NULL.

**Required filter for EVERY query**: `WHERE col != 'null' AND TRIM(col) != '' AND col IS NOT NULL`

### 3.2 True Missing Rates (out of 10,088)

| Column | Missing | % | Notes |
|---|---|---|---|
| `capacity` | 7,581 | **75.1%** | includes `"0"` |
| `recency_of_page_update` | 6,541 | **64.8%** | |
| `numberDoctors` | 6,468 | **64.1%** | includes `"0"` |
| `yearEstablished` | 5,284 | **52.4%** | |
| `email` | 1,518 | 15.1% | |
| `officialWebsite` | 1,667 | 16.5% | |
| `phone_numbers` | 340 | 3.4% | |
| `equipment` | 225 | 2.2% | |
| `procedure` | 146 | 1.4% | |
| `capability` | 122 | 1.2% | |
| `latitude` | 118 | 1.2% | |
| `source_ids` | 87 | 0.9% | |
| `description` | 82 | 0.8% | |
| `name` | 65 | 0.6% | |

### 3.3 Non-Numeric Values in Numeric Columns

- `capacity`: 3 rows contain URLs/JSON arrays. Always use `TRY_CAST(capacity AS INT)`.
- `distinct_social_media_presence_count`: has float lat/lon values leaked in. Always `TRY_CAST`.

### 3.4 Column Cross-Contamination

| Column | Corrupted rows | Content |
|---|---|---|
| `facilityTypeId` | 19 | URLs, JSON coordinates, hex hashes |
| `operatorTypeId` | 14 | URLs, JSON coordinates, booleans |

### 3.5 Junk Records (~60-70 rows, < 1%)

- **54 rows** with 0 populated fields — scraping artifacts (markdown fragments, job titles, contact snippets)
- Records where `unique_id` contains paragraph text instead of a UUID
- Records where `name` is a JSON array of specialties (`["radiology","cardiology",...]`)
- Records where `name` is NULL/empty/`"null"` (65 rows)

**Recommendation**: Exclude with `WHERE fields_populated >= 7 AND name IS NOT NULL AND name != 'null' AND name NOT LIKE '[%'`

---

## 4. Identity & Uniqueness Verification

### 4.1 unique_id is NOT Unique

**11 duplicate `unique_id` values** found (22 rows total). Cannot be used as a primary key without deduplication.

**Action**: Generate a surrogate PK for Lakebase sync (e.g., `ROW_NUMBER()` or `MD5(unique_id || name || address_zipOrPostcode)`).

### 4.2 Name-Based Duplicates

- **16 groups** (32 rows) share the same `LOWER(TRIM(name))` + city + state
- Examples: Malhotra Super Speciality Hospital (Baddi), Trustwell Hospitals (Bengaluru), Yadgire Super Specialty Hospital (Amravati)
- Some are true duplicates; others may be distinct departments

### 4.3 Address-Based Duplicates

- 15+ groups share the same pincode + address_line1
- Two patterns: (a) exact duplicates (same name, same address) and (b) co-located facilities (different clinics in same medical corridor)
- HCG Hospitals in Ahmedabad appears 3x at the same address

### 4.4 Coordinate Proximity

- 7 groups with 4+ facilities within ~111m of each other
- Most are distinct facilities in medical hubs (Nagpur, Gurugram, Hyderabad)
- Some confirm duplicates found by other methods (HCG Ahmedabad)

### 4.5 Entity Resolution Clusters

| Cluster Size | Count | Total Rows |
|---|---|---|
| 1 (singleton) | 9,948 | 9,948 |
| 2 (pair) | 11 | 22 |

**99% singletons** — entity resolution caught very few duplicates. The methods above reveal additional duplicates it missed.

---

## 5. Source Provenance — What "50 Sources" Really Means

### 5.1 Source ID Sharing

| Sharing Bucket | Num Source IDs |
|---|---|
| Unique to 1 facility | 34,834 (77%) |
| 2-5 facilities | 9,784 (22%) |
| 6-20 facilities | 609 (1.3%) |
| 21-100 facilities | 60 (0.1%) |
| 100+ facilities | 1 (artifact) |

**77% of source_ids are unique to one facility** — generally good provenance.

### 5.2 Source Types

Only **two types** exist:
- **"overture"** — Overture Maps Foundation (Meta/Microsoft/AWS/TomTom collaborative open-data project). Dominates.
- **"dynamic"** — web-scraped/API-fetched data. Secondary.

**Low type diversity** — nearly all facilities come through the same pipeline.

### 5.3 Top URL Domains

| Domain | Appearances |
|---|---|
| www.practo.com | 33,178 |
| www.facebook.com | 18,422 |
| www.justdial.com | 16,161 |
| www.medindia.net | 5,178 |
| www.onefivenine.com | 4,236 |
| www.proptiger.com | 2,492 |
| www.hexahealth.com | 2,460 |
| www.mappls.com | 1,944 |
| pmc.ncbi.nlm.nih.gov | 732 |
| en.wikipedia.org | 793 |

### 5.4 Critical Insight

**"50 sources" ≠ 50 independent confirmations.** It means 50 sub-records aggregated primarily from Practo, Facebook, and JustDial — a small number of directory aggregators that often parrot the same upstream data.

**For trust scoring**: Raw source count is inflated. **Domain diversity** (distinct domains in `source_urls`) is a much stronger signal than raw count.

---

## 6. Free-Text Pattern Analysis

### 6.1 Capability Field

**First-element boilerplate** (top repeated):
| First Capability | Count |
|---|---|
| Outpatient dental clinic | 174 |
| 24/7 emergency care | 86 |
| IVF program | 49 |
| NABH accredited | 46 |
| Open 24 Hrs | 44 |
| Private hospital | 44 |
| Multispeciality hospital | 36 |

Semantic duplicates abound: "24/7 emergency care", "Provides 24/7 emergency care", "Open 24 hours", "24x7 emergency care" = same thing.

**Full-array exact duplicates**: Only 16 groups (61 rows) — most facilities have at least somewhat unique capability text overall.

### 6.2 Procedure Field — 11% Phantom Data

| Pattern | Count | Issue |
|---|---|---|
| `[]` | 724 | Empty array stored as "populated" |
| `[""]` | 318 | Array with empty string |
| `["",""]` | 41 | Array with multiple empty strings |
| **Total phantom** | **1,083** | **10.7% of dataset** |

Beyond phantom data, hospital chains share procedure templates (3-12 facilities each with identical text).

### 6.3 Equipment Field — Naming Chaos

Top items and their variant problem:
| Item | Count | Variants |
|---|---|---|
| CT scanner | 576 | also "CT Scan" (77), `"CT scanner` with leading quote (artifact) |
| MRI scanner | 339 | |
| Wheelchair accessible | 246 | 6+ naming variants totaling ~900 rows |
| Ultrasound machine | 225 | |
| ECG machine | 211 | |
| X-ray imaging equipment | 205 | also "X-ray machine" (146), "Digital X-ray system" (160), "X-ray imaging system" (98) |

**Normalization is essential** before using equipment for any classification.

### 6.4 Description Field — 6% Non-Unique

- 161 groups (590 rows) share first 200 chars with another facility
- Top "descriptions": `"Hospital"` (40x), `"Open 24 Hrs"` (34x), `"Dental Clinic"` (30x), `"Providing exceptional cardiac care to the community"` (22x)
- These carry zero information beyond what `facilityTypeId` already provides

### 6.5 Implications for Trust Scoring

Free-text presence alone is a **weak signal**. Must filter:
- Empty arrays (`[]`, `[""]`) — don't count as "has procedure"
- One-word descriptions ("Hospital", "Clinic") — no information gain
- Boilerplate first elements — generic "24/7" or "NABH" alone is not discriminating

**Better signal**: Description length > 50 chars AND procedure array size > 2 after filtering empties AND capability array with 3+ genuinely distinct items.

---

## 7. Cross-Field Correlations

### 7.1 Source Count → Data Completeness (STRONG correlation)

| Sources | N | Avg Fields /7 | Avg Capability Len | Avg Equipment Len | Avg Procedure Len |
|---|---|---|---|---|---|
| 1 | 820 | 4.58 | 590 | 94 | 366 |
| 2-5 | 1,153 | 4.56 | 616 | 107 | 384 |
| 6-10 | 1,324 | 4.59 | 649 | 106 | 387 |
| 11-20 | 2,466 | 4.73 | 904 | 138 | 495 |
| 21-50 | 4,238 | 5.27 | 1,923 | 365 | 881 |

**3.3x more capability text, 3.9x more equipment text at 21-50 sources vs single.** Source count IS correlated with richness — it's just not the whole story.

### 7.2 Capacity → Richness (LINEAR correlation)

| Size | N | Avg Equipment Items | Avg Procedure Items | Avg Sources |
|---|---|---|---|---|
| Small (1-50) | 1,000 | 7.9 | 18.8 | 29.0 |
| Medium (51-200) | 922 | 12.1 | 23.4 | 32.2 |
| Large (201-500) | 369 | 18.9 | 30.4 | 39.4 |
| Very Large (500+) | 213 | 25.0 | 33.9 | 41.8 |

Larger hospitals are better documented — makes sense, they attract more web coverage.

### 7.3 Age → Digital Presence (OLDER = more established)

| Era | N | Avg Sources | Has Page Update | Avg Followers |
|---|---|---|---|---|
| Pre-1990 | 961 | 30.7 | 53% | 31,364 |
| 1990-2005 | 1,457 | 29.0 | 46% | 7,243 |
| 2006-2015 | 1,427 | 25.7 | 41% | 16,549 |
| Post-2015 | 943 | 20.6 | 33% | 1,662 |

Older facilities have had decades to accumulate web references and followers.

### 7.4 Public vs Private (PUBLIC = better data)

| Operator | N | Avg Sources | Avg Fields /5 | Avg Capability Len | Has Recency |
|---|---|---|---|---|---|
| Private | 8,842 | 22.8 | 3.09 | 1,252 | 34% |
| Public | 471 | 32.8 | 3.34 | 1,852 | **85%** |
| Unknown | 775 | 14.1 | 2.63 | 647 | 24% |

Public facilities have 44% more sources, 48% longer text, and **85% page-update rate** (vs 34% private). Likely due to government transparency mandates.

---

## 8. Geographic Analysis

### 8.1 State Distribution (top 10)

| State | Facilities | Avg Sources |
|---|---|---|
| Maharashtra | 1,575 | 22.7 |
| Gujarat | 981 | 22.1 |
| Uttar Pradesh | 919 | 22.3 |
| Tamil Nadu | 780 | 21.3 |
| Karnataka | 529 | 24.3 |
| Kerala | 483 | 22.6 |
| West Bengal | 477 | 23.9 |
| Punjab | 469 | 24.9 |
| Haryana | 462 | 25.2 |
| Telangana | 421 | 23.0 |

### 8.2 Pincode Join

- **9,568** (94.8%) match India Post pincode directory
- **520** (5.2%) unmatched
- Pincode ambiguity: 18,108 clean (92.5%), 1,391 map to 2 districts (7.1%), 87 map to 3+ (0.4%)

### 8.3 NFHS-5 Join

- 706 rows, 698 distinct districts, 36 states/UTs
- **454 districts** (65%) match to at least 1 facility
- **244 districts** (35%) show zero facilities — could be data gaps OR real medical deserts

### 8.4 Highest Health Burden Districts

| District | State | Anaemia % | Diabetes % | Hypertension % | Burden Index |
|---|---|---|---|---|---|
| Hugli | West Bengal | 75.1 | 19.7 | 24.1 | 0.396 |
| Paschim Medinipur | West Bengal | 81.5 | 17.9 | 19.3 | 0.396 |
| Tapi | Gujarat | 77.4 | 15.8 | 25.2 | 0.395 |
| Kargil | Ladakh | 92.0 | 7.3 | 18.7 | 0.393 |
| Dakshin Dinajpur | West Bengal | 82.0 | 17.5 | 17.6 | 0.390 |

West Bengal dominates (5 of top 10).

---

## 9. Facility Type & Operator Breakdown

| Type | Count | Avg Sources | Has Capacity |
|---|---|---|---|
| hospital | 5,637 | 27.8 | 2,380 (42%) |
| clinic | 3,782 | 16.2 | 119 (3%) |
| dentist | 490 | 15.5 | 4 (<1%) |
| missing | 126 | 7.7 | 0 |
| corrupted | 19 | 1.0 | 1 |

Hospitals have 1.7x more sources than clinics. Clinics almost never have capacity data.

---

## 10. Field Completeness Distribution

| Fields Populated (/12) | Count | % |
|---|---|---|
| 0 | 54 | 0.5% |
| 1-6 | 64 | 0.6% |
| 7 | 87 | 0.9% |
| 8 | 599 | 5.9% |
| 9 | 3,109 | 30.8% |
| 10 | 3,383 | 33.5% |
| 11 | 1,971 | 19.5% |
| 12 | 821 | 8.1% |

**92% of records have 8+ fields** — the dataset is generally well-populated. Only 118 records (1.2%) are truly sparse.

---

## 11. Revised Trust Scoring Recommendations

Based on the deep investigation, the original trust formula needs these changes:

### Signals to KEEP (validated)
- **Source count** — still useful but should be normalized differently (see below)
- **Completeness score** — validated by correlation analysis
- **Consistency flag** — 15 confirmed impossible-claims cases

### Signals to REVISE

| Original | Issue | Revised Approach |
|---|---|---|
| Raw source count (0-50, 30% weight) | Inflated by aggregator directories | Use **domain diversity** (distinct domains in source_urls). Cap at 15 distinct domains. |
| Text presence as signal | 11% phantom procedures, 6% boilerplate descriptions | Filter: require length > 50 chars AND non-empty array after removing `""` elements |
| Cluster score (15% weight) | 99% singletons, effectively zero discrimination | **Drop entirely** or reduce to 2% tiebreaker |
| Digital activity score | `affiliated_staff_presence` and `custom_logo_presence` = 0 for 99.99% | Use only `recency_of_page_update` + `TRY_CAST(distinct_social_media_presence_count AS INT)` |

### Signals to ADD

| New Signal | Source | Rationale |
|---|---|---|
| Domain diversity | `source_urls` → distinct domains | Stronger than raw count; 15 distinct domains >> 50 from same 3 sites |
| Authoritative source presence | Check for pmc.ncbi.nlm.nih.gov, wikipedia, .gov.in, .nic.in in source_urls | Government/academic references carry more weight |
| Text specificity score | Description length + procedure items (after filtering empties) + capability items > 3 | Separates genuinely documented facilities from boilerplate-only |
| Operator bonus | `operatorTypeId = 'public'` | Public facilities have 85% recency rate and 44% more sources |

### Proposed Revised Formula

```
overall_score = 0.25 * domain_diversity_score       (distinct domains / 15, capped at 1.0)
              + 0.20 * completeness_score            (key fields populated / 5)
              + 0.20 * text_specificity_score         (filtered text quality metric)
              + 0.15 * digital_activity_score         (recency + social count)
              + 0.10 * source_count_score             (raw count / 50, kept but demoted)
              + 0.05 * authoritative_source_bonus     (has .gov/.nic/pubmed/wikipedia)
              + 0.05 * operator_bonus                 (public = 1.0, private = 0.5, unknown = 0.0)
              - 0.15 if consistency_flag              (capacity/doctor mismatch)
```

### Data Quality Flags for App UI

| Flag | Condition | User-facing label |
|---|---|---|
| Consistency anomaly | capacity > 200 AND doctors 1-3 | "Capacity/staffing mismatch" |
| Suspected duplicate | Same normalized name + city + state as another record | "Possible duplicate" |
| Limited data | < 7 populated fields | "Limited information available" |
| Geo uncertain | lat/lon outside India OR pincode ambiguous | "Location uncertain" |
| Boilerplate claims | Capability is only generic phrases, description < 50 chars | "Generic claims only" |
| Phantom data | procedure = `[]` or `[""]` | (Don't display "Procedures" section) |

---

## 12. Key Takeaways

1. **Source count is useful but inflated** — domain diversity is the real signal. "50 sources" often = same 3 directories.
2. **Free-text is rich but needs filtering** — 11% phantom procedures, 6% boilerplate descriptions, massive equipment naming inconsistency.
3. **The dataset IS generally good** — 92% of records have 8+ fields, only ~70 rows are true junk.
4. **`unique_id` cannot be trusted as PK** — 11 duplicates exist. Generate surrogate keys.
5. **Public facilities are gold standard** — 85% have recent updates, 44% more sources. Use as calibration benchmark.
6. **Entity resolution missed duplicates** — only caught 22 rows, but name+address matching finds 32+ more.
7. **West Bengal emerges as critical** — highest health burden AND has facility coverage, ideal for trust analysis.
8. **35% of NFHS districts have zero facilities** — communicate uncertainty: could be data gap, not medical desert.
