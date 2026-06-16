# Track 1 Plan — Facility Trust Desk

**Last updated:** 2026-06-16
**Scope:** Track 1 only. Tracks 2–4 will get their own plan docs.
**Reads from:** `bronze-structure.md` (column dictionary), `bronze-eda.md` (missingness profile), `silver-design.md` (silver foundation table), `gold-design.md` (canonical schemas + formulas).

---

## 1. The user and the question

**Persona:** A non-technical mission planner at Virtue Foundation, evaluating whether a specific facility can do what it claims before sending a surgical team there.

**The question they're trying to answer in 30 seconds:** *"Can I trust this hospital's claim that it does cardiac surgery?"*

**What success looks like:** the planner can browse a list of hospitals, click into one, see a clear trust verdict with why, see every claim made about the facility alongside the sources behind those claims, flag the record for follow-up, and move on.

That's it. We do not build:
- Faceted search on the trust board (per user direction).
- Claim-level URL provenance — **we don't have that mapping in the data** (see §4).
- Inline editing or override of trust scores.
- Side-by-side comparison of two facilities.
- Bulk-action UI.

---

## 2. What we deliver — two screens

### 2.1 Trust Board — `/`

A scrollable, sortable list of facilities ranked by trust.

**Display per row:**
- Trust badge (Green / Amber / Red dot)
- Facility name
- City, state
- Type (hospital/clinic/dentist) as a small chip
- `n_sources` and `n_distinct_domains` as small text ("23 sources / 8 domains")
- A "view detail" link

**Controls:**
- Search box: name `LIKE '%query%'` (case-insensitive). No fuzzy matching v1.
- Sort: trust score DESC (default), or name A→Z.
- Pagination: 25 rows per page.
- *Optional* state filter dropdown (~37 options) — confirmed nice-to-have, not load-bearing.
- **No facets** (per user direction — type, operator, score-range filters are out of scope).

**Why this minimal:** the trust board is a navigation surface, not a destination. The destination is the detail page.

### 2.2 Facility Detail — `/facility/<facility_pk>`

The page that does the actual work.

**Layout, top to bottom:**

1. **Header strip**
   - Name, type chip, city / state.
   - Trust badge + numeric score (e.g., `Green · 78/100`).
   - One primary action: **Shortlist** (button → writes to `user_reviews`).

2. **Why this score** (collapsed accordion, opens on click)
   - Five horizontal bars, one per component, each labeled and showing the component value 0.0–1.0.
   - Plain-English line under the bars: `"23 sources from 8 distinct domains; 4 of 5 key fields populated; gov/academic source present."`
   - **No editable weights, no recompute button.** It's a read-only explanation.

3. **Consistency warning banner** *(only shown when `consistency_flag = TRUE`)*
   - Yellow strip: `"⚠ This facility reports a capacity of 1,200 beds with 1 doctor. The doctor count is likely a pipeline default, not the real value."`
   - Single banner. We do NOT enumerate every data quality issue here — that's Track 4's job.

4. **Description**
   - The `description` field as paragraph text. If it's just `"Hospital"` or other boilerplate, render as `<i>"No descriptive summary in source data."</i>` instead.

5. **Claims** (three accordions, collapsed by default)
   - **Capability** — bulleted list of `capability_clean` elements.
   - **Procedure** — bulleted list of `procedure_clean` elements. Section hidden if empty after cleanup.
   - **Equipment** — bulleted list of `equipment_clean` elements. Section hidden if empty.

6. **Sources** (the rubric requirement — *"cite the underlying facility text"*)
   - Header line: *"This record was synthesized from {n_sources} sources across {n_distinct_domains} distinct domains. The FDR pipeline does not record which source backs which individual claim, so we list all sources at the facility level below."*
   - Table:
     | # | URL | Domain | Type |
     |---|---|---|---|
     | 1 | (clickable URL) | practo.com | dynamic |
     | 2 | ... | en.wikipedia.org | dynamic |
   - Authoritative-source rows (`.gov.in`, `.nic.in`, `pubmed.*`, `wikipedia.org`) get a green check icon.
   - Aggregator-source rows (`practo.com`, `facebook.com`, `justdial.com`, etc.) get a small "directory" tag — gives the user context that this is a directory listing, not an independent endorsement.

7. **Activity** (collapsed by default)
   - Any `user_reviews` rows for this `facility_id`. "Sarah shortlisted this on 2026-06-14." If empty, hidden.

**That's the entire detail page.** No tabs, no maps, no related-facility carousel. Resist scope creep.

---

## 3. The trust score — revised, with justification

### 3.1 What the previous formulas got wrong

Three iterations exist in the project (CLAUDE.md, ADR-002, silver-design §8 / data-analysis §11.5). They share two problems:

1. **Weights are intuitions, not derivations.** Every doc says "0.25 × domain_diversity + 0.20 × completeness + ..." with no justification beyond "this seems right."
2. **Some components are statistically redundant or confounded** (see §3.2 below).

We can do better with five components, weights derived from how each signal behaves in the actual data, and an out-of-formula consistency penalty.

### 3.2 Component selection

Decisions based on the bronze EDA findings:

| Component | Decision | Justification |
|---|---|---|
| `domain_diversity_score` = `min(n_distinct_domains / 15, 1.0)` | **KEEP — heaviest weight** | Strongest discriminator. Per `bronze-structure.md`: median 5 distinct domains, p75=9, p90=15, max=50. The cap at 15 saturates only the top 10% of facilities. Hardest signal to game — each domain represents an independent aggregator/registry/article, vs raw `n_sources` which is dominated by 5 directory aggregators (Practo + Facebook + JustDial + Sulekha + IndiaMart account for ~50% of all mentions). |
| `completeness_score` = `n_fields_populated_key / 5` | **KEEP — second weight** | Validated by data-analysis §7.1: facilities with more sources have systematically more populated fields (avg 5.27 of 7 fields at 21–50 sources vs 4.58 at 1 source). This is a quality-of-record signal, not a quality-of-source signal — they're complementary. |
| `text_specificity_score` (binary 0 or 1) = `description_len > 50 AND text_specificity_score = 1.0 IF \|capability_clean\| > 3 AND \|procedure_clean\| > 2 AND length(description) > 50 ELSE 0.0` | **KEEP — third weight** | Catches the boilerplate-only records (40 facilities have `description='Hospital'`, 30+ have phantom `procedure=[]`, etc.). Binary because the EDA showed the distinction between "has substantive text" vs "doesn't" is much sharper than fine-grained text length matters. Captures the bulk of the dropped `claim_specificity_score` (which used `ai_classify`) without the LLM cost. |
| `digital_activity_score` = average of `(recency_score, social_score)` | **KEEP — small weight** | `recency_score` = `1.0 if updated within 6 months, 0.5 if within 2 years, 0.0 otherwise` (only 35% of facilities have any recency data). `social_score` = `min(distinct_social_media_presence_count / 5, 1.0)`. Real signal but weakly correlated with quality — it measures web presence more than data quality. Worth a small weight, not big. |
| `authoritative_source_bonus` (binary 0 or 1) = `1.0 IF has_authoritative_source ELSE 0.0` | **KEEP — smallest weight** | EDA shows only 12.4% of facilities have a `.gov.in`, `.nic.in`, `pubmed.*`, or `wikipedia.org` URL. Rare, so it earns a small weight. When present, it's a strong tie-breaker between two otherwise similar facilities. |
| `source_count_score` = `min(n_sources / 50, 1.0)` | **DROP** | Statistically redundant with `domain_diversity_score`. Once you've controlled for domain diversity, raw source count adds little — and what it does add is biased toward aggregator-heavy facilities, which is the opposite of what we want to reward. |
| `operator_bonus` (public=1, private=0.5, unknown=0) | **DROP** | Confounded. EDA correlation §7.4 shows public facilities have better data, but the *reason* is they're older/larger/state-mandated to publish data — which is already captured in the source/recency/completeness signals. Adding `operator_bonus` double-counts those. Also penalizes private (88% of dataset) by default. Solution: surface `operatorTypeId` as a side filter on the trust board, not as a score input. |
| `cluster_score` | **DROP** | Per `bronze-structure.md` and `bronze-eda.md`: 99% singletons. Already removed from silver-design. |
| `consistency_flag` penalty | **KEEP — apply outside the weighted sum** | Per `bronze-structure.md`: 68 facilities (0.7%) are flagged. When this is true, the record actively contradicts itself — not a minor confidence reduction, an active red flag. Subtract 20 points (was 15) to reflect that. |

### 3.3 Final formula

```
overall_score = 100 * GREATEST(0, MIN(1.0,
    0.40 * domain_diversity_score
  + 0.25 * completeness_score
  + 0.20 * text_specificity_score
  + 0.10 * digital_activity_score
  + 0.05 * authoritative_source_bonus
)) - (20 IF consistency_flag ELSE 0)
```

Then floored at 0.

### 3.4 Why these weights

The weights answer a single question: *"how much should we believe a facility based on signal X alone?"* Logic:

- **0.40 — domain diversity** is heaviest because it's the *most discriminating signal that's hardest to inflate*. It directly represents independent corroboration. The 15-cap is well-calibrated (top 10% saturate, median 5).
- **0.25 — completeness** is next because it's a quality-of-record signal that operates independently of provenance. A facility with 8 distinct domains but 1/5 fields populated should not be treated like a facility with 8 distinct domains and 5/5 fields.
- **0.20 — text specificity** filters out boilerplate-only records. Roughly 6% of records would be stranded in low score territory by this term alone — appropriate, since they have no actionable claims.
- **0.10 — digital activity** because it correlates with quality but doesn't directly measure it. Low weight reflects that.
- **0.05 — authoritative bonus** because it's rare (12.4%) and serves mainly as a tiebreaker between otherwise-similar facilities. Earning it is meaningful; lacking it shouldn't punish.
- **0.20 penalty — consistency flag** is large because internal contradiction is a different kind of issue than missing data. A 1,000-bed hospital with 1 doctor isn't "low confidence", it's "this record is wrong." Penalty is large enough to reliably push such records out of Green.

Sanity check against actual data:

| Profile | Expected band |
|---|---|
| Top facility (15+ domains, 5/5 fields, rich text, recent updates, has gov source) | Green, score ≈ 95–100 |
| Median facility (5 domains, 3/5 fields, decent text, no recency, no auth) | Amber, score ≈ 45–55 |
| Single-domain dental clinic (1 domain, 2/5 fields, boilerplate text, no recency, no auth) | Red, score ≈ 10–20 |
| Big hospital with consistency flag (10 domains, 5/5 fields, rich text, recent, no auth) | Score ≈ 75 − 20 = 55 → Amber |

The flagged-hospital case is the most important test: a hospital with otherwise-strong data but capacity/doctor mismatch lands in Amber, not Green. That's the right call — we're saying "good provenance, suspect content."

### 3.5 Bands

| Badge | Range | Meaning |
|---|---|---|
| Green (High Trust) | 70 – 100 | Well-corroborated by independent sources; populated; recent; consistent. |
| Amber (Medium) | 40 – 69 | Some signals present, gaps in others. Verify before acting. |
| Red (Low Trust) | 0 – 39 | Sparse, single-domain, or internally inconsistent. Treat claims as unverified. |

Bands are designed so the median facility lands in Amber (calibrated above). Verifies: about 30% of facilities should be Green, 50% Amber, 20% Red — we'll measure on real data and adjust the cutpoints if the distribution is badly skewed.

---

## 4. Provenance — what we have, what we don't

The rubric requires *"cite the underlying facility text for any important claim."* What we honestly have:

| Have | Don't have |
|---|---|
| Every claim's raw text (each element of `capability_clean`/`procedure_clean`/`equipment_clean`) | Per-claim source mapping |
| Every source URL at the facility level, paired with its type (`source_links_clean`) | Which URL backed which claim |
| Every source's domain (extracted) and type (`overture`/`dynamic`/`constant`/`mongo_*`) — paired struct, not parallel arrays (bronze emits arrays of unequal length and would desync if filtered independently) | A timestamped trail of when each source was last checked |

The FDR pipeline does GenAI extraction first, then entity resolution to merge source-records into one facility record. The merge loses per-claim attribution. We can't reconstruct it without re-running the pipeline.

**The honest UI fix:** the Sources section header explicitly says *"the FDR pipeline does not record which source backs which individual claim."* The user gets:
- Every raw claim, exactly as the pipeline saw it (so they can verify against the listed URLs themselves).
- Every URL clickable, with domain + source type shown.

This is more honest than a fake claim-URL mapping, and it satisfies the rubric ("show the underlying facility text") because the claims themselves *are* the underlying text.

---

## 5. Schema for Track 1

Track 1 reads from `facilitylens_silver.facilities_enriched` (the shared foundation; column dictionary lives in `silver-design.md §3`) and writes one gold table.

**Silver columns Track 1 depends on** — if any go missing, Track 1 breaks:

| Column | Used for |
|---|---|
| `facility_pk` | PK throughout |
| `unique_id`, `name`, `facilityTypeId`, `operatorTypeId` | Display, board chip |
| `address_city`, `address_stateOrRegion` | Display, optional state filter |
| `description` | Detail body + `text_specificity_score` input |
| `capability_clean`, `procedure_clean`, `equipment_clean` | Detail accordions + `text_specificity_score` input |
| `source_links_clean` (paired URL+Type struct) | Detail Sources table — render one row per element so the Type chip stays glued to its URL |
| `n_sources`, `n_distinct_domains`, `has_authoritative_source` | Trust score inputs |
| `n_fields_populated_key` | `completeness_score` input |
| `recency_of_page_update`, `distinct_social_media_presence_count` | `digital_activity_score` input |
| `numberDoctors`, `capacity`, `consistency_flag` | Consistency penalty + banner copy |

Everything above already exists in `silver-design.md §3.2 / §3.3`. **Don't duplicate the dictionary here** — if a column needs to change, edit silver-design.md and update this list to point at it.

**Outside Track 1 scope but already in silver:** `nfhs_district`, `nfhs_state`, `geo_confidence`, `geo_ambiguity`, `specialties_clean`, `specialty_tags` (T2 + T3).

### 5.1 Gold — `workspace.facilitylens_gold.trust_scores`

Schema, formula, and reference build SQL live in `gold-design.md §2`. Track 1's contribution is the *justification* for those weights (§3 of this doc), the UI reads, and the band cutpoints — implementation is shared.

### 5.2 What we DON'T need for T1

| Not built for T1 | Reason |
|---|---|
| `district_desert_scores` (gold) | Track 2 only |
| `facility_index_source` (gold) | Track 3 only (Vector Search) |
| `data_quality_report` (gold) | Track 4 only |
| `facility_sources` (silver flat) | The detail page can `EXPLODE(source_urls_clean)` per-row; one facility at a time, no perf concern |
| Materialized views for board pagination | 10k rows; Lakebase indexes on `(band DESC, overall_score DESC)` are sufficient |

---

## 6. Build order for T1 (~3 hours, solo, assumes silver is built)

Silver is owned by `silver-design.md §10`. Track 1's work starts at gold.

1. **Gold `facilitylens_gold.trust_scores`** — 30 min. One CTE that selects from `facilitylens_silver.facilities_enriched`, computes the components, applies the band cutoffs. Pure arithmetic over already-derived inputs.
2. **Lakebase sync** — 20 min. Sync `facilities_enriched` and `trust_scores` to Lakebase as `facility` and `trust` tables; indexes on `(facility_pk)` and `(overall_score DESC, band)`.
3. **App routes**:
   - `/` Trust Board — 45 min. Dash DataTable with sort + search + pagination. Reads `SELECT ... ORDER BY overall_score DESC LIMIT 25 OFFSET ?`.
   - `/facility/<facility_pk>` Detail — 60 min. Single SQL fetch + render the 6 sections in §2.2.
4. **Component bars on detail** — 15 min. Five inline `dbc.Progress` bars from the gold component values.
5. **Sources table** — 20 min. `EXPLODE` the silver arrays in app code; render as DataTable with auth-source / aggregator chips.
6. **Shortlist action** — 15 min. POST → `INSERT INTO user_reviews`.

---

## 7. Open questions

1. **Cutpoints (70/40) — measured or assumed?** Sketched. After silver lands, compute the actual score distribution and adjust by ±5 if the median isn't ≈50. **Lean: build with 70/40, measure, adjust if needed.**
2. **State side filter on trust board — yes or no?** No facets, but a state dropdown is free in Dash (`dcc.Dropdown`) and useful. **Lean: keep it.**
3. **Aggregator-vs-authoritative chips on the Sources table — both, or only authoritative?** The aggregator tag is honest ("directory listing, not endorsement") but adds visual noise. **Lean: both, small text — the honesty matters for the demo.**

The trust formula in §3 is implemented in `gold-design.md §2`. If we change weights, change both places.
