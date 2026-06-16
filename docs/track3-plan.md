# Track 3 Plan — Referral Copilot

**Last updated:** 2026-06-16
**Reads from:** `bronze-eda.md` + `bronze-structure.md` (column profile + parse rates), `silver-design.md` (silver foundation), `gold-design.md` (T1 trust + the existing T3 source projection).
**Depends on:**

- `facilitylens_silver.facilities_enriched` — built. Has lat/lon, `is_in_india_bounds`, phone variants, address_line1/2/3, `nfhs_state`, `nfhs_district`, `geo_confidence`, `specialty_tags`, the four cleaned text arrays, description, type/operator, `facility_pk`.
- `facilitylens_gold.trust_scores` — built. `overall_score`, `band`.
- `facilitylens_gold.facility_index_source` — built (9,863 rows, CDF on). **Will be re-run** after the schema extension in §6.
- `facilitylens_gold.facilitylens_facility_index` — **does not exist.** The Vector Search endpoint + index have to be provisioned from scratch against the new gold schema. The pre-redesign `agent/` code targets the obsolete `workspace.facilitylens.*` layout and is unusable as-is.

**Compatible with T1, T2, T4 by construction** — every change is additive. No existing column on any silver/gold table is renamed or removed.

---

## 1. The user and the question

A coordinator at Virtue Foundation (or a partner NGO, or a district health officer) has **a patient and a clinical need** in front of them. They ask one question:

> **"Where should I send this patient?"**

To answer responsibly, three things must be true at once. The data fights us on each:

1. **The facility actually does this thing.** Capability/procedure/equipment text is messy free-form medical English with phantom-array contamination (28% phantom equipment per `bronze-structure.md`, 11% phantom procedure). Keyword filters miss long-tail clinical needs ("obstetric fistula repair", "ASD/VSD repair").
2. **The patient can actually reach it.** The bronze India Post pincode directory has lat/lon columns but they're junk — 12,007 of 165,627 rows are the literal `'NA'`, parseable values include `233M` as a max, and ranges fall outside India. `silver-design.md §4` deliberately drops them. Distance has to come from somewhere clean.
3. **We're not lying about confidence.** Recommending a 95%-similarity Red-band facility with 1 source above a 75%-similarity Green-band facility with 23 sources is the failure mode the rubric grades us on. Every result row must carry trust + match + distance visibly, and weak result sets must announce themselves before the user scrolls.

That's the problem. Everything else is implementation in service of those three.

### What's novel here

Industry referral tools (1mg, Practo enterprise, hospital-network search) rank by similarity and quietly hide weak results. **We surface them with a banner that says "no Green-band facility matches — verify by phone."** The speaker called communicating uncertainty an "unsolved area in industry"; the honesty strip in §2.3 is the concrete answer.

The other unusual angle is the **"From facility X" deep-link from Trust Board** (Flow A in §2.1). Most facility search is patient-centric; clinical referral is *facility-forwarding-a-patient* centric. Wiring that directly into the page mirrors the real workflow.

Everything else (VS + composite ranking + Dash form) is conventional — and that's the point. Innovation is in the *posture*, not the architecture.

---

## 2. What we deliver — one screen, one workflow, three referral flows

A coordinator does this in **under 60 seconds**:

1. Types the clinical need in plain English ("pediatric cardiac surgery", "fistula repair").
2. Specifies an origin — a known facility, a 6-digit pincode, or nothing (state-only mode).
3. Picks a state.
4. Sees a ranked top-10 list. Each row carries Trust / Match / Distance, the literal matched substring, phone, address, sources.
5. Clicks **Shortlist**, **Referred here**, or **Flag** — all write to `user_reviews`.

**Three inputs, no nested filter panels.** Operator type, specialty bucket, and min-band filters are intentionally cut from v1 — the honesty strip already announces band counts, the free-text query already covers specialty intent, and 88% of facilities are private so an operator filter has low information gain. Defer until user testing demands them (§11).

### 2.1 Three referral flows from the same form

These are **not parallel UI modes**. The form has a single "From" field that accepts either a facility (typeahead) or a pincode (6 digits) or nothing. The flow is determined by what the user fills in.

| Flow                  | Trigger                | Origin lat/lon                                                                              | Distance signal                 | Use case                                                                                                                                                                 |
| --------------------- | ---------------------- | ------------------------------------------------------------------------------------------- | ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **A — From facility** | "From: Apollo Mumbai"  | facility's own lat/lon (already in silver)                                                  | continuous (haversine)          | Clinical referral chain — the most realistic workflow. Coordinator is on Facility Detail, clicks **"Refer this patient elsewhere"** → Referral Copilot lands pre-filled. |
| **B — From pincode**  | "From pincode: 560001" | `pincode_centroid` table (§5.1); pincodes without coverage fall straight to state-only mode | continuous (haversine)          | Patient's home pincode. Coordinator types it.                                                                                                                            |
| **C — State only**    | both blank             | none                                                                                        | binary (in-state = 100, else 0) | Coordinator only knows the state, **or** the pincode wasn't in coverage.                                                                                                 |

Flow A is unlocked by a deep-link `/referral?from_facility=<facility_pk>` from the trust board / facility detail / map view. Flow B and C just use the form.

### 2.2 Layout

```
┌─────────────────────────────────────────────────────────────────────┐
│  Need:    [ obstetric fistula repair ___________________________ ] │
│                                                                     │
│  From:    ( ) Facility  [ typeahead ▼ ]                             │
│           ( ) Pincode   [ 6 digits ___ ]                            │
│           ( ) State only                                            │
│  In:      [ State: Maharashtra ▼ ]                  [ Search ]      │
├─────────────────────────────────────────────────────────────────────┤
│ ⓘ Top 10 of 47 in Maharashtra. 8 Green · 2 Amber · 0 Red.           │
│   Closest: 12 km · Farthest shown: 184 km. Origin: Apollo Mumbai.   │
├─────────────────────────────────────────────────────────────────────┤
│ 🟢  Apollo Hospital, Andheri          Hospital · Mumbai, MH         │
│     Trust 78/100  ·  Match 91%  ·  18 km                            │
│     Match: "...comprehensive obstetric care, fistula repair         │
│     surgery, urogynecology team, Pelvic Floor Reconstruction..."    │
│     ☎ +91 22 2626 7676    📍 Plot 1, Sector 23, Andheri West        │
│     Sources: 23 across 8 domains  ·  gov/academic source ✓          │
│     [ Shortlist ]  [ Referred here ]  [ Flag ]                      │
│ 🟡  ...                                                              │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.3 The honesty strip — load-bearing UX

Always rendered above the result cards, even (especially) when results are weak. This is where we earn the rubric points; most referral tools sweep weak results under the rug.

| Condition               | Strip text                                                                                                               |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| ≥1 Green result         | `Top {N} of {M} in {state}. {g} Green · {a} Amber · {r} Red. Closest: {km} km. Origin: {label}.`                         |
| No Green, has Amber/Red | `⚠ No Green-band facility in {state} matches "{query}". Showing {n} Amber + {m} Red — verify by phone before referring.` |
| Zero VS matches         | `⚠ No facility's claim text matches "{query}". Closest specialty bucket: {bucket} ({n} facilities). [Search broader →]`  |
| Pincode unrecognized    | `ℹ Pincode {pin} not in our coverage — using state-level search. Distance ranking disabled.`                             |
| All matches > 500 km    | `ℹ Closest matching facility is {km} km away in {state}. Expand to neighboring states?`                                  |

Templated strings — not LLM-generated. Drift-free.

### 2.4 Result-card invariants

Five things on every card, always in this order:

1. **Trust badge + name + type/city** — the at-a-glance verdict.
2. **Three numbers in one line: Trust / Match / Distance** — components decomposed, never hidden behind a single composite. (Distance shows "—" or "in state" in Flow C.) Tooltip on each.
3. **Match snippet** — literal substring of `embedding_text` containing the query terms with ±50 chars context. **Never** LLM-generated narrative.
4. **Phone + address + sources line** — actionable contact info.
5. **Three actions** — `Shortlist`, `Referred here`, `Flag` → `user_reviews`.

Reuse `components/uncertainty_badge.py` from T1 for the Trust badge.

---

## 3. The ranking — three signals, one composite, deterministic

```
final_score = 0.40 * trust_signal       -- T1 overall_score, 0–100
            + 0.40 * match_signal       -- VS similarity * 100
            + 0.20 * proximity_signal   -- 100 * exp(-distance_km / 50)  in Flow A/B
                                        -- 100 if in-state else 0       in Flow C
            - 30 IF band='Red'          -- hard penalty
            - 15 IF consistency_flag    -- second hard penalty
```

| Signal                               | Weight | Why                                                                                                                                                                                   |
| ------------------------------------ | -----: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `trust_signal` (T1 `overall_score`)  |   0.40 | The rubric requires uncertainty propagation. Same weight as match means a Green-band 75 beats a Red-band 95 with equal match — arithmetically ensured.                                |
| `match_signal` (VS similarity × 100) |   0.40 | The whole point of the page. Equal weight with trust because under-rewarding match collapses to "show the high-trust hospitals" — already what the trust board does.                  |
| `proximity_signal`                   |   0.20 | Decay constant 50 km: facility at 50 km gets ~37, at 0 km gets ~100. Tunable. Smaller weight because for surgical referrals "right hospital 200 km away" beats "wrong one next door." |
| `Red` penalty                        |    −30 | Floor a Red-band 35 below any Amber match. Hard exclusion is too brittle — we still show Red, just buried.                                                                            |
| `consistency_flag` penalty           |    −15 | 68 facilities are flagged (`capacity ≥ 200 AND numberDoctors BETWEEN 1 AND 3`). Self-contradicting; never lead.                                                                       |

**Edge cases:**

- VS hard-filter on `nfhs_state` (the one mandatory pre-filter; pushed into the VS metadata filter at request time, costs nothing).
- Lat/lon nulls: drop those rows in `_rank` after the VS call (handles the 6 out-of-India outliers and any rows VS returns with NULL coords).

Rule-based composite over deterministic signals. **No LLM rerank.** Defensible to a judge in one tooltip.

---

## 4. AI capabilities — one mandatory model, one optional, nothing else

| Capability                                                        | Where                                                                                                                                                            | Why this, why not more                                                                                                                                                                                                                       |
| ----------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Vector Search index** over `embedding_text`                     | New: `workspace.facilitylens_gold.facilitylens_facility_index` over `facility_index_source` with `databricks-gte-large-en`                                       | The only piece that _can't_ be deterministic. Long-tail medical vocabulary needs semantic match. The existing `agent/vs_setup.py` targets the obsolete `workspace.facilitylens.*` layout — we provision fresh against the new gold contract. |
| **(Optional - don't implement) Foundation Model query expansion** | `app/agents.py::_maybe_expand` calling `databricks-meta-llama-3-1-70b-instruct`, 1 call per search, ≤60 tokens output, gated by `ENABLE_QUERY_EXPANSION` env var | Improves recall on rare specialties by ~10–20% in spot checks ("fistula repair" → also "VVF, RVF, urogenital, reconstructive pelvic"). Cheap. **Off by default for v1.**                                                                     |
| **NOT used: LLM rerank**                                          | —                                                                                                                                                                | Introduces non-determinism. Hides why a result was chosen. Adds latency. Trust signal already dominates the right answers.                                                                                                                   |
| **NOT used: LLM-generated card narratives**                       | —                                                                                                                                                                | Hallucination risk on a clinical referral page. We extract a literal substring of `embedding_text` instead.                                                                                                                                  |
| **NOT used: MAS supervisor**                                      | —                                                                                                                                                                | The page is a UI form, not a chat tool. Direct VS SDK call from `app/agents.py` is symmetric with how T1/T2/T4 read silver/gold via `app/db.py`.                                                                                             |
| **NOT used: UC function**                                         | —                                                                                                                                                                | Empty-state UX (the five honesty-strip cases) needs imperative control flow. Trivial in Python, ugly in SQL.                                                                                                                                 |

Net AI surface: **one embedding model call per search**, optionally a second tiny generation call.

---

## 5. Silver — one new tiny table, no schema change to existing tables

Everything T3 needs from silver is already on `facilities_enriched`. The only addition is one **derived centroid table** built from the facility cloud — self-consistent, no external data.

### 5.1 `facilitylens_silver.pincode_centroid`

```sql
-- scripts/silver/08_pincode_centroid.sql
CREATE OR REPLACE TABLE workspace.facilitylens_silver.pincode_centroid AS
SELECT
  address_zipOrPostcode                AS pincode,
  AVG(latitude)                        AS lat,
  AVG(longitude)                       AS lon,
  COUNT(*)                             AS n_facilities
FROM workspace.facilitylens_silver.facilities_enriched
WHERE is_in_india_bounds = TRUE
  AND address_zipOrPostcode IS NOT NULL
GROUP BY address_zipOrPostcode;
```

Expected ~3,217 rows (one per pincode that has ≥1 in-bounds facility, per `bronze-eda.md`).

A `district_centroid` table was considered as a fallback when the typed pincode has zero facilities, but it covers a long-tail (~5% of inputs) we already handle gracefully — pincodes outside coverage drop to **Flow C (state-only)** with the `ℹ Pincode not in our coverage` honesty-strip line. Ship `district_centroid` only if pincode coverage gaps prove painful in user testing (§11).

### 5.2 What we explicitly do NOT change

- `facilities_enriched` — no new columns. Lat/lon, `is_in_india_bounds`, `phone_numbers_clean`, `officialPhone`, `address_line1` are all already there.
- `pincode_district_lookup` — untouched. We never trust the bronze pincode lat/lon (silver-design §4).
- `nfhs_district`, `district_population`, `specialty_taxonomy`, `district_name_mapping` — untouched.

Build cost: ~5 minutes. Slots in as file 8 in `scripts/silver/`.

---

## 6. Gold — extend `facility_index_source`, no other table touched

`trust_scores`, `district_desert_scores`, `data_quality_report` are not changed. T1, T2, T4 stay byte-identical.

`facility_index_source` gets **four columns appended** by editing `scripts/gold/04_facility_index_source.sql`:

```sql
SELECT
  fe.facility_pk,
  fe.unique_id,
  fe.name,
  fe.facilityTypeId,
  fe.operatorTypeId,
  fe.address_city,
  fe.address_stateOrRegion,
  fe.nfhs_district,
  fe.nfhs_state,
  fe.geo_confidence,
  fe.specialty_tags,
  CONCAT_WS(' ', ...)                          AS embedding_text,   -- unchanged
  ts.overall_score,
  ts.band,
  fe.n_sources,
  fe.n_distinct_domains,
  fe.has_authoritative_source,
  fe.consistency_flag,

  -- NEW for T3
  fe.latitude,                                                       -- haversine input
  fe.longitude,                                                      -- haversine input
  COALESCE(fe.officialPhone,
           element_at(fe.phone_numbers_clean, 1))    AS primary_phone,  -- card display
  fe.address_line1,                                                  -- card display

  CURRENT_TIMESTAMP                              AS last_computed
FROM workspace.facilitylens_silver.facilities_enriched fe
LEFT JOIN workspace.facilitylens_gold.trust_scores ts
  ON fe.facility_pk = ts.facility_pk;
```

The 6 out-of-India lat/lon outliers stay in the table — we drop them at runtime in `_rank` (`df.dropna(subset=['latitude','longitude'])` plus the `is_in_india_bounds` check) so the gold contract stays maximally stable. The four new columns become VS-filterable metadata on the next sync. The embedding column doesn't change, so the index doesn't need to be recreated — but we _are_ recreating it from scratch anyway (§7) because it doesn't exist yet against the new gold layout.

### What we explicitly do NOT add to gold

- No `referral_results` aggregation table. Each query is small, fresh, and parameterized — pre-aggregation buys nothing.
- No `referral_history` table. `user_reviews` already records `Shortlist`/`Referred here`/`Flag` actions.
- No new gold table for query expansion synonyms. If we add expansion, it's a deterministic dict in app code — too small to be a table.

---

## 7. Vector Search — provision from scratch against the new gold contract

The pre-redesign artifacts in `agent/` (vs_setup.py, agent_bricks_setup.py, ds1_setup.py) target `workspace.facilitylens.*` and column names like `facility_id`, `resolved_state_nfhs`, `district_name`. They're stale (the README flags itself). T3 builds new.

### 7.1 What we provision

| Artifact                                        | Spec                                                                                           |
| ----------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| **Endpoint**                                    | `facilitylens-vs-endpoint` (STANDARD, BYOC if Free Edition supports — verify)                  |
| **Index**                                       | `workspace.facilitylens_gold.facilitylens_facility_index`                                      |
| **Source table**                                | `workspace.facilitylens_gold.facility_index_source` (extended schema from §6)                  |
| **Embedding model**                             | `databricks-gte-large-en` (Databricks-managed, no API key)                                     |
| **Embedding source column**                     | `embedding_text`                                                                               |
| **Primary key**                                 | `facility_pk`                                                                                  |
| **Sync mode**                                   | `DELTA_SYNC` (CDF already enabled on the source table)                                         |
| **Filterable columns** (metadata, not embedded) | `nfhs_state`, `facilityTypeId`, `operatorTypeId`, `band`, `specialty_tags`, `consistency_flag` |

### 7.2 Build script — `agent/vs_setup_v2.py` (new, replaces stale `vs_setup.py`)

Two functions, idempotent, one-shot:

```python
def ensure_endpoint(w: WorkspaceClient) -> str:
    # Create or update facilitylens-vs-endpoint (STANDARD)
    # Wait until ONLINE
    ...

def ensure_index(w: WorkspaceClient) -> str:
    # Create delta-sync index over facility_index_source
    # Wait until READY (initial sync ~5–10 min for 9,863 rows)
    ...
```

The old `agent/vs_setup.py` and `agent_bricks_setup.py` stay on disk but are not imported by app code. We keep them as a reference for the pattern; they get deleted in a cleanup pass after T3 lands.

### 7.3 What we don't rebuild

- **No MAS supervisor** for T3. The page calls VS directly. (T1/T2 don't use MAS either; T4 may or may not — out of scope for this plan.)
- **No UC functions** (`fn_referral_search` etc.). Stale. Optional cleanup.
- **No Knowledge Assistant.** Stale.

---

## 8. Runtime — `app/agents.py`, plain Python (rewrite, not extend)

The existing `app/agents.py` is **legacy code from the pre-redesign MAS layout**. `_call_mas`, `_final_text`, `_function_output`, `trust_query`, `desert_query`, `data_quality_query`, `sql_keyword_search`, the existing `referral_query`, and the old `vector_search` all target obsolete column names (`facility_id`, `resolved_state_nfhs`, `unique_id` PK) and a MAS endpoint that was never re-deployed against the new gold contract. **None of T1, T2, T4 pages call into this module** — they read silver/gold via `app/db.py`.

Action: **delete the entire current `app/agents.py` and replace with a minimal module that holds only `referral_query` and its helpers.** No backward-compat shim; nothing else imports it.

Sketch of the new module:

```python
def referral_query(
    query_text: str,
    state: str,                            # required (mandatory dropdown)
    from_facility_pk: str | None = None,   # Flow A
    from_pincode: str | None = None,       # Flow B
    limit: int = 10,
) -> dict:
    # 1. Resolve origin
    origin = _resolve_origin(from_facility_pk, from_pincode, state)
    # → returns ('facility'|'pincode'|'state_only', lat?, lon?, label)

    # 2. VS pre-filter — only state is pushed in (we cut the rest of the form)
    raw = vs_client.similarity_search(
        index_name=VS_INDEX,
        query_text=query_text,
        filters={"nfhs_state": state.upper()},
        columns=[
            "facility_pk", "unique_id", "name",
            "facilityTypeId", "operatorTypeId",
            "address_city", "address_line1",
            "nfhs_state", "nfhs_district", "geo_confidence",
            "primary_phone", "specialty_tags",
            "latitude", "longitude",
            "overall_score", "band",
            "n_sources", "n_distinct_domains",
            "has_authoritative_source", "consistency_flag",
            "embedding_text",   # for snippet extraction
        ],
        num_results=30,                  # over-fetch by 3× for rerank headroom
        query_type="HYBRID",             # BM25 + dense
    )

    # 3. Drop rows with bad coords (out-of-India outliers, NULLs)
    # 4. Distance + composite rank in pandas
    df = _rank(raw, origin, query_text)

    # 5. Snippet extraction (deterministic, ±50 chars around matched terms)
    df['snippet'] = df['embedding_text'].apply(
        lambda txt: _extract_snippet(txt, query_text)
    )

    # 6. Honesty strip
    strip = _build_strip(df, state, origin, query_text)

    return {
        "strip": strip,
        "results": df.head(limit).to_dict('records'),
        "source": "vector_search",
    }
```

Helpers:

- `_resolve_origin` — looks up `pincode_centroid` (cached at app startup); pincodes outside coverage drop straight to state-only mode.
- `_rank` — vectorized haversine + composite score, sort descending. Microseconds over 30 rows. Filters lat/lon nulls and out-of-India outliers up front.
- `_extract_snippet` — find the longest run of query terms in `embedding_text`, return ±50 chars of context. Fully deterministic.
- `_build_strip` — emits one of the five templated strings from §2.3.

Pincode centroid loaded once at app boot:

```python
# app/agents.py module level
_PINCODE_CENTROIDS = db.query_df(
    "SELECT pincode, lat, lon FROM pincode_centroid"
).set_index('pincode').to_dict('index')
```

~50 KB. O(1) lookup. Refreshed on app reload.

### 8.1 Latency budget

| Step                                          |             Time |
| --------------------------------------------- | ---------------: |
| VS hybrid query with metadata filter          |       ~80–150 ms |
| Pandas distance + composite rank over 30 rows |            ~5 ms |
| Snippet extraction over 30 rows               |            ~5 ms |
| Templated honesty strip                       |            <1 ms |
| Network + Dash callback overhead              |          ~100 ms |
| **Total**                                     |  **~200–300 ms** |

Comfortably under the 1-second target. The bottleneck is VS itself.

---

## 9. Persistence

Three actions, one table. Reuses `user_reviews` (gold-design `§C8`) — no schema change.

| Action        | `user_reviews.action`              | When                                           |
| ------------- | ---------------------------------- | ---------------------------------------------- |
| Shortlist     | `'shortlist'`                      | Coordinator wants to batch this for review     |
| Referred here | `'referred'` _(new — add to enum)_ | Audit trail — we sent a patient here           |
| Flag          | `'flag'`                           | Bad data / wrong recommendation. Feeds Track 4 |

`value` field carries the original `query_text` for context. Idempotent on `(facility_pk, user_id, action)`. Shortlists feed the existing **My Work** page.

**One-line schema change before build:** add `'referred'` to the action whitelist comment in the gold-design `user_reviews` DDL. No production data exists yet.

---

## 10. Build order (T3, solo, ~3 hours)

Assumes silver + gold (T1, T2, T4) already built per `silver-design.md` and `gold-design.md`.

| #   | Step                                                                                                                    |   Time |
| --- | ----------------------------------------------------------------------------------------------------------------------- | -----: |
| 1   | Silver — add `08_pincode_centroid.sql`. Run.                                                                            |  5 min |
| 2   | Gold — edit `04_facility_index_source.sql` (4 new columns appended). Re-run.                                            | 10 min |
| 3   | VS — write `agent/vs_setup_v2.py`. Provision endpoint (`facilitylens-vs-endpoint`).                                     | 20 min |
| 4   | VS — provision delta-sync index (`facilitylens_facility_index`). Wait for initial sync (~5–10 min).                     | 15 min |
| 5   | Smoke-test the index — 5 hand-picked queries (cardiac, dialysis, fistula, MRI, general surgery), confirm top-K is sane. | 15 min |
| 6   | App — **delete legacy `app/agents.py` entirely**, write new minimal module per §8.                                      | 60 min |
| 7   | App — rewrite `app/pages/referral.py` per §2 (form + honesty strip + result cards).                                     | 60 min |
| 8   | App — wire Shortlist / Referred-here / Flag → `db.write_review`. Add `'referred'` to the enum.                          | 15 min |
| 9   | Manual end-to-end: Flow A (deep link from Trust Board), Flow B (pincode), Flow C (state only). Verify honesty strip.    | 30 min |

**Total:** ~3 hours.

---

## 11. Deferred until v2 (or user testing demands them)

- **`district_centroid` fallback table.** Currently pincodes outside `pincode_centroid` coverage drop straight to state-only mode. Add the district-centroid table only if user testing shows the long tail of unfamiliar pincodes is painful.
- **Operator filter (public/private).** 88% of facilities are private — toggling it has low information gain. Add when public-facility-only workflows surface.
- **Specialty bucket dropdown.** `specialty_tags` is in VS metadata; we just don't expose a filter chip for it in v1. Free-text query already covers intent.
- **Min-band dropdown.** Redundant with the honesty strip, which already announces "0 Green, 6 Amber" up front.
- **`max_distance_km` filter.** Distance is a ranking signal, not a hard filter — "right hospital 200 km away beats wrong one next door."
- **Foundation Model query expansion.** Marked do-not-implement in §4. ~10–20% recall lift on long-tail queries; revisit if first-demo recall feels weak.
- **Map view on the page.** Out of scope. `/map` already exists; deep link from results.
- **Decay constant 50 km.** Heuristic. Tunable. If demo queries reveal it's too steep, raise to 75 or 100.
- **Cleanup of stale `agent/` files** (`vs_setup.py`, `agent_bricks_setup.py`, `ds1_setup.py`, README). Delete after the new VS scripts are proven; not part of T3 build itself.
