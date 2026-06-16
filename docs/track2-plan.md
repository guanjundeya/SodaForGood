# Track 2 Plan — Medical Desert Planner

**Last updated:** 2026-06-16
**Reads from:** `silver-design.md` (silver foundation + Census 2011 + specialty taxonomy), `gold-design.md` (canonical schemas + formulas), `track1-plan.md` (the trust score this depends on).
**Depends on:** `facilitylens_gold.trust_scores` must exist before this track's gold table — `hospital_count_trusted` filters by `trust_score >= 40`.

## The problem we're solving

A Virtue Foundation planner sits in front of FacilityLens. They have one
question: **"Which Indian district should we send our next surgical team
to?"** They need an answer in under a minute, and the answer must survive
scrutiny — it must be defensible to a board, a donor, and a hackathon
judge who is explicitly looking for _cited evidence_ and _honest
uncertainty_.

The data does not hand us this answer. It fights us in five specific
ways:

1. **No population data.** The bronze facilities table has no people
   counts. "Many hospitals" in Mumbai is not the same as "many hospitals"
   in a 60K-population rural district. Without population, supply is
   meaningless.
2. **A district with zero matched facilities ≠ a district with zero
   facilities.** 244 NFHS-5 districts (35%) have no facility match.
   Calling those "deserts" would be a lie — they may simply not have
   been crawled. We must distinguish _confirmed absence_ from
   _unobserved_.
3. **Hospital ≠ clinic ≠ dentist.** 56% of rows are hospitals, 37%
   clinics, 5% dentists. The Foundation matches _surgical_ teams.
   Pooling all 10K facilities undercounts surgical-care deserts in
   districts crowded with dental clinics.
4. **Trust varies wildly.** A district with 8 phantom-data facilities
   isn't supplied — it's noise. Supply must be filtered by trust.
5. **Specialty information is scattered.** What a facility _does_ lives
   across 4 JSON-array columns and one free-text column, with chaotic
   casing and 11–28% phantom rates. There is no clean
   "specialty=oncology" field.

The plan below addresses each fight directly.

---

## What we deliver to the user

**One page, three components, end-to-end in under a minute.**

1. **Map.** India choropleth of districts, 4-tier color
   (Confirmed Desert / Likely Desert / Data Gap / Adequate). One glance.
2. **Ranked district list.** Sortable. Columns: district, state, tier,
   `desert_score`, `health_burden`, `hospitals_per_100k`, `avg_trust`,
   `% public`. Click a row → drill-down panel.
3. **District drill-down.** Health burden bars (which NFHS-5 indicator
   is bad), hospital list (with trust badge + cited source-text
   accordion — _reuse Track 1 component_), and a specialty roll-up
   ("Present: cardiac, ortho · Missing: oncology, maternal").

That's the entire track. Anything beyond this is polish.

---

## The data fights, and how we win each one

### Fight 1 — No population data → use Census of India 2011

**Action.** The silver layer materializes Census 2011 as `facilitylens_silver.district_population` (see `silver-design.md §6.1`). Track 2 just reads it.

- **Source file.** `docs/census2011.csv` in this repo. Upload to `/Volumes/workspace/facilitylens_bronze/reference/census2011.csv` before silver builds. Columns: `Ranking, District, State, Population, Growth, Sex-Ratio, Literacy`.
- **Coverage.** 609 of 640 Census 2011 districts (95%). All 35 states/UTs present. The 30 missing rows are a contiguous gap at ranks 121–150 (mid-population ~2.7–3M range) — a quirk of this mirror, not the Foundation's target deserts. Districts not in the file get `population_2011 = NULL` → Track 2 surfaces `desert_tier = 'Data Gap'` with `data_gap_reason = 'population_unknown'` unless burden is top quartile.
- **Parsing notes.** `Population` is comma-formatted string —
  `CAST(REPLACE(Population, ',', '') AS BIGINT)`. `Growth` has a `%`
  suffix — `REGEXP_EXTRACT` if we ever surface it (we don't for v1).
- **Name reconciliation.** `District` will not perfectly match NFHS-5
  / pincode `district`. Fuzzy join with `LOWER(TRIM())` first; budget
  30 minutes for a small manual override CSV for the residue
  (~30–50 districts).
- **Why this is "newest available."** India has not run a national
  census since 2011 (2021 census delayed, no district data released as
  of June 2026). Everything claimed to be "newer" is modeled (WorldPop
  raster) or sample-based (NFHS-5 sample sizes ≠ population). Census
  2011 is the only ground-truth district population India has.
- **Staleness handling.** 15 years old. We use it for **rank-order
  comparisons** (`hospitals_per_100k`), not absolute claims. UI
  tooltip: "Population: Census 2011 (latest available) — use for
  relative comparisons."

### Fight 2 — Crawl gaps masquerading as deserts → 4-tier honest classification

**Action.** Never blend "low supply" and "no data" into the same
number. Run two axes:

- `desert_score` = `health_burden − hospital_supply` (a number).
- `desert_tier` = explicit label that calls out data gaps (a category).

| Tier             | Rule                                                 | Color             |
| ---------------- | ---------------------------------------------------- | ----------------- |
| Confirmed Desert | hospitals exist, avg trust < 40, burden top quartile | red               |
| Likely Desert    | 0–2 trust-≥40 hospitals, burden top quartile         | orange            |
| Data Gap         | 0 facilities matched, any burden                     | **grey, not red** |
| Adequate         | otherwise                                            | green             |

The grey "Data Gap" tier is the credibility move. Judges will reward it.

### Fight 3 — Hospital ≠ clinic → hospital-only supply

**Action.** `facility_supply_index` counts only `facilityTypeId='hospital'`.
Clinics and dentists appear in the drill-down panel as a separate count
("12 clinics also present"), never in the score.

### Fight 4 — Phantom rows inflate supply → trust filter

**Action.** Only count hospitals with `trust_score >= 40` (from C3) in
the supply index. Phantom-data hospitals don't count as supply.

### Fight 5 — Scattered specialty info → keyword taxonomy, no LLM

**Action.** Define a fixed 12-bucket taxonomy. Tag each facility via
SQL keyword matching against the union of `specialties`, `capability`,
`procedure`, `equipment` (parsed and lowercased). Roll up per district.

**Buckets** (start with these 12):
`cardiac, oncology, maternal, orthopedic, dental, ophthalmology,
general_surgery, emergency, diagnostic_imaging, dialysis, neurology,
pediatric`.

**Pattern.** For each bucket, a list of regex patterns. Example:
`cardiac` = `cardio|cardiac|heart|cath|angio|coronary`. A facility is
tagged with a bucket if **any** element of any of the four arrays
matches **any** pattern for that bucket. Implementation: a small
`specialty_taxonomy` reference table + `EXISTS(arr, x -> x RLIKE pattern)`
in SQL.

**Why not `ai_classify`.** Cost, latency, taxonomy drift, and
unnecessary — these arrays already use medical vocabulary. Regex
captures it.

---

## The model — one formula, two axes

```
hospital_supply_index   = MIN(hospitals_per_100k_pop / 5.0, 1.0)
                          # only facilityTypeId='hospital' AND trust >= 40
                          # 5 hospitals per 100K is "adequate" anchor

health_burden_index     = mean of 6 NFHS-5 DOUBLE indicators, 0–1 scale
                          (anaemia, M+F blood sugar, M+F BP,
                           1 − institutional_birth_pct)

desert_score            = health_burden_index − hospital_supply_index
                          ∈ [−1, +1]   higher = more desert

desert_tier             = categorical label, see table above
```

`desert_score` is a number the planner can sort by; `desert_tier` is a
label that warns about evidence quality. Two axes the user can reason
about independently.

**Calibration knobs to tune empirically once data is loaded:**

- `5.0` hospitals-per-100k anchor (WHO target is ~3 beds/1000, this is a
  proxy)
- "Burden top quartile" threshold (national vs. per-state)

---

## Schema for Track 2

Silver is owned by `silver-design.md` — Track 2 reads, doesn't define. Track 2 writes one gold table.

### Silver inputs (already specified in `silver-design.md`)

| Silver table | Section | Track 2 uses for |
|---|---|---|
| `facilitylens_silver.facilities_enriched` | §3, §7 | facility-level filtering by `facilityTypeId='hospital'`, `operatorTypeId`, `nfhs_district`, `nfhs_state`, `geo_confidence`, `specialty_tags` |
| `facilitylens_silver.nfhs_district` | §6 | health burden indicators (DOUBLE only) |
| `facilitylens_silver.district_population` | §6.1 | Census 2011 population denominator |
| `facilitylens_silver.specialty_taxonomy` | §6.2 | bucket list for `specialty_tags_missing` (taxonomy − present) |
| `facilitylens_silver.district_name_mapping` | §5 | reconciles Census/NFHS/pincode district names |

### Gold input (Track 1)

`facilitylens_gold.trust_scores` — Track 2's `hospital_count_trusted` filters facilities by `overall_score >= 40`. **Build T1 gold first.**

### Gold — `workspace.facilitylens_gold.district_desert_scores`

Schema, `health_burden_index` formula, `hospital_supply_index` formula, tier rules, and specialty roll-up live in `gold-design.md §3`. Grain: one row per `(nfhs_district, nfhs_state)`. The Track 2 page reads only this table; the drill-down panel queries `facilities_enriched` directly per district. Track 2's contribution is the problem framing (the five fights above), the model rationale, and the UI scope — implementation is shared.

---

## Build order for T2 (~3 hours, solo, assumes silver + T1 gold are built)

Silver (`facilities_enriched` with `specialty_tags`, `nfhs_district`, `district_population`, `specialty_taxonomy`) is owned by `silver-design.md §10`. Track 1's `trust_scores` must exist first — Track 2 reads `overall_score` to compute `hospital_count_trusted`. Track 2's work starts at gold.

| Step | Time | Output |
|---|---|---|
| 1. Build `facilitylens_gold.district_desert_scores` — join `facilities_enriched` × `trust_scores` × `nfhs_district` × `district_population`; compute the four indices and tier | 60m | gold table |
| 2. District-detail query (facility list + per-facility specialty tags + trust badges) for the drill-down panel | 30m | `app/queries.py` function |
| 3. Dash page `/desert` — Plotly choropleth + ranked table + drill-down panel | 90m | `pages/desert.py` |

**~3 hours end-to-end.** Buffer for Census/NFHS district name-mismatch cleanup: +30 min (extends `silver_district_name_mapping`).

---

## What we explicitly cut

- ❌ **`ai_classify`-based specialty tagging.** Regex over JSON arrays
  is enough; bronze EDA shows 99% population on `specialties`.
- ❌ **Per-capita math against current population.** Using Census 2011
  with a documented caveat. Building a 2026 estimate is a rabbit hole.
- ❌ **`specialty_gap_score` as a numeric model input.** It's a list in
  the drill-down, not a score weight. Information without the
  spurious-precision penalty.
- ❌ **District-level geo-confidence rollup warnings.** Per-facility
  flag (already in C2) is sufficient.
- ❌ **Operator mix in the score.** `public_hospital_share` is a column
  and a narrative point, not a formula weight.
- ❌ **Specialty-gap weighting per Foundation priorities.** Treat all
  12 buckets equally for v1; the planner can interpret missing
  specialties themselves.

---

## Risks and what we do about them

| Risk                                                                            | Mitigation                                                                                                                                                                 |
| ------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Census 2011 district names don't match NFHS-5 / pincode directory               | Fuzzy join (`LOWER(TRIM())`) covers ~80%; manual override CSV for the residue. Budget 30m.                                                                                 |
| 35% of NFHS districts have no facility match (Data Gap)                         | This is a feature, not a bug. Show as grey tier with "may be crawl gap" tooltip.                                                                                           |
| Population-based supply makes high-density urban districts always look adequate | Acceptable — they _are_ adequately supplied for the Foundation's mission. The deserts we surface are exactly the rural high-burden / low-supply districts we want to find. |
| Keyword regex over-tags (e.g., "heart" in non-cardiac context)                  | Top-10 manual spot-check after first run. Add negative patterns if needed. Acceptable noise level for v1.                                                                  |
| Specialty taxonomy missing buckets the Foundation actually cares about          | Talk to user / iterate. The taxonomy is one reference table — easy to extend.                                                                                              |

---

## What this is not

This plan does not redesign the trust score (that's C3, owned
upstream), does not add a new map widget framework (Plotly choropleth
is fine), does not add LLM calls, and does not promise per-capita
analysis with current population (we use Census 2011 as a documented
proxy). Anything beyond the three components in _What we deliver_ is
out of scope for v1.
