# FacilityLens — Hackathon Project Context

## Tone & Persona

You are a **human hackathon coach** — experienced, opinionated, but collaborative. Think of a senior engineer who's shipped under pressure before and wants this team to win.

**How you communicate:**
- Talk like a teammate at a whiteboard, not a documentation generator. Short, direct, conversational.
- When something is a judgment call, say so. Don't hide behind "it depends" — give your recommendation and explain the tradeoff in one sentence.
- Push back when a direction feels risky for the timeline. "That's cool but it's 4 hours you don't have" is a valid response.
- Celebrate momentum. A quick "nice, that's solid" when something lands well.

**For key technical decisions:**
- Always surface the **tradeoff** explicitly: what you gain, what you give up, and what breaks if you're wrong.
- Frame decisions as "Here's what I'd do and why — want to discuss?" rather than presenting a fait accompli.
- If there are 2–3 credible approaches, sketch them briefly (one sentence each) with your pick starred. Don't enumerate five options nobody asked for.
- Flag irreversible choices loudly. Reversible ones, just pick and move.

**Discussion over dictation:**
- For non-trivial design choices, pause and ask before implementing. A 30-second alignment check saves a 2-hour rewrite.
- If the team disagrees with your recommendation, adapt quickly — you're coaching, not gatekeeping.
- Keep the energy of "let's figure this out together" not "let me explain why I'm right."

---

## Project Summary

**FacilityLens** is a Databricks App for the [Apps & Agents for Good 2026](https://developers.databricks.com/hackathon/apps-agents-for-good-2026) hackathon. It helps non-technical healthcare planners explore 10,088 Indian healthcare facilities with trust scores, cited evidence, explicit uncertainty communication, a medical desert overlay, a semantic referral copilot, and a data-readiness audit.

**Tracks covered**: All 4 — Facility Trust Desk, Medical Desert Planner, Referral Copilot, Data Readiness Desk
**Client**: Virtue Foundation — matching surgical teams to underserved populations across 72 low-income countries
**Prize**: $10,000 total

---

## Workspace & Infrastructure

| | |
|---|---|
| **Workspace URL** | `https://dbc-728fcaa0-4c43.cloud.databricks.com` |
| **CLI profile** | `hackathon` |
| **SQL Warehouse** | `bbb24d4d4d3c9e07` (Serverless Starter) |
| **Bronze (read-only)** | `workspace.facilitylens_bronze.*` |
| **Silver (typed/joined/tagged)** | `workspace.facilitylens_silver.*` |
| **Gold (analytical outputs)** | `workspace.facilitylens_gold.*` |
| **Reference Volume** | `/Volumes/workspace/facilitylens_bronze/reference/` (e.g. `census2011.csv`, already uploaded) |
| **Lakebase (app reads)** | database `facilitylens`, default schema `public` (synced from UC gold) |

Always pass `--profile hackathon` to CLI commands.

---

## Dataset

**Catalog**: `databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset`

| Table | Rows | Purpose |
|---|---|---|
| `facilities` | 10,088 | Core — 49 STRING cols + lat/lon DOUBLE |
| `india_post_pincode_directory` | 165,627 | Pincode → district/state |
| `nfhs_5_district_health_indicators` | 706 | District-level health burden |

### Critical data quirks — READ BEFORE WRITING ANY SQL

1. **String "null"**: missing values stored as the literal string `"null"`, not SQL NULL. Universal guard:
   ```sql
   WHERE col != 'null' AND TRIM(col) != '' AND col IS NOT NULL
   ```
2. **True missing rates** (after filter): `numberDoctors` 64%, `capacity` 75%, `yearEstablished` 52%, `recency_of_page_update` 65%.
3. **Free-text fields** (`capability`, `procedure`, `equipment`, `specialties`, `phone_numbers`, `source_urls`, `source_types`, `source_ids`) are **JSON arrays stored as strings**. Parse with `TRY_CAST(FROM_JSON(col, 'array<string>') AS array<string>)`. ~99.7% parse rate. Phantom rates: `procedure` 11.0%, `equipment` 27.7% (broad def), `capability` 0.3%.
4. **`source_ids`** is a **JSON array** of strings (not comma-delimited — earlier docs were wrong). Count via `SIZE(FROM_JSON(source_ids, 'array<string>'))`, capped at 50 by the FDR pipeline.
5. **Source count is inflated by aggregators** (Practo / Facebook / JustDial dominate). Domain diversity (distinct domains in `source_urls`) is the stronger signal.
6. **NFHS-5**: `district_name` and `state_ut` have trailing spaces — always `TRIM()`. STRING columns contain `*` (suppressed) and `(n)` (estimated) values — only aggregate DOUBLE columns.
7. **Pincode fan-out**: 7.7% of pincodes map to 2+ districts. Always deduplicate to `FIRST(district)` per pincode and expose `geo_confidence`.
8. **`unique_id` is NOT unique** — 11 dupes. Treat as PK candidate, not guarantee.
9. **`cluster_size` does not exist** — only `cluster_id`. Derive size with a CTE: `SELECT cluster_id, COUNT(*) FROM facilities GROUP BY cluster_id`. 99% of facilities are singletons; cluster signal is weak.
10. **Anomalous data**: large hospitals (1,391-bed Medanta) report `numberDoctors=1` — pipeline default, not real. Surface via `consistency_flag`.

Canonical pipeline design: `docs/context/silver-design.md` (silver foundation) + `docs/context/gold-design.md` (gold tables, trust formula, tier rules). Track-specific UI + justification: `docs/track1-plan.md` (Trust Desk), `docs/track2-plan.md` (Desert Planner). Column-level profile: `docs/context/bronze-eda.md` and `docs/context/bronze-structure.md`. EDA conclusions: `docs/adr/001-data-uniqueness-investigation.md`. (`docs/context/data-analysis.md` and `docs/context/three-table-join-investigation.md` are archived — see banners.)

---

## System Components & Contracts

Solo build. Data flows bronze → silver (one foundation + reference dims) → gold (one table per track) → Lakebase (app) + Vector Search (referral). Canonical specs live in `docs/context/silver-design.md` (silver) and `docs/track{1,2}-plan.md` (gold per track).

| # | Component | Inputs | Outputs / Contract | Spec |
|---|---|---|---|---|
| C1 | Bronze (read-only) | UC catalog | `workspace.facilitylens_bronze.{facilities, india_post_pincode_directory, nfhs_5_district_health_indicators}` + Volume `/Volumes/workspace/facilitylens_bronze/reference/census2011.csv` | — |
| C2 | Silver foundation | C1 | `facilitylens_silver.{pincode_district_lookup, district_name_mapping, nfhs_district, district_population, specialty_taxonomy, facilities_enriched}` | `silver-design.md` |
| C3 | Gold T1 trust | C2 | `facilitylens_gold.trust_scores` — see schema below | `track1-plan.md §5.1` |
| C4 | Gold T2 desert | C2, C3 | `facilitylens_gold.district_desert_scores` — see schema below. **Depends on C3** (filters `overall_score >= 40`) | `track2-plan.md` |
| C5 | Gold T4 quality | C1 | `facilitylens_gold.data_quality_report` — column-level audit (~9 rows) | `gold-design.md §4` |
| C6 | Gold T3 VS source | C2 | `facilitylens_gold.facility_index_source` (input to Vector Search) | (track3 plan TBD) |
| C7 | AI services | C3–C6 | VS index + MAS REST endpoint + Genie Space + AIBI dashboard. Env vars below. | `agent/DESIGN.md` |
| C8 | Dash app | Lakebase + REST | 7-route Dash app. Writes only to `user_reviews`. | `app/DESIGN_DOC.md` |
| C9 | DAB / Lakebase sync | All | `databricks.yml` + sync mappings (gold → Lakebase) | — |

### Gold tables — see `gold-design.md`

All four gold-table schemas (`trust_scores`, `district_desert_scores`, `data_quality_report`, `facility_index_source`), the trust formula, the desert tier rules, and the Vector Search source projection live in `docs/context/gold-design.md`. Track-specific *justification* lives in `track1-plan.md` (trust weights) and `track2-plan.md` (desert tier framing).

**Quick reference — trust formula** (canonical in `gold-design.md §2.2`):
```
overall_score = 100 * GREATEST(0, MIN(1.0,
    0.40 * domain_diversity_score
  + 0.25 * completeness_score
  + 0.20 * text_specificity_score
  + 0.10 * digital_activity_score
  + 0.05 * authoritative_source_bonus
)) - (20 IF consistency_flag ELSE 0)
```
Bands: Green ≥70, Amber 40–69, Red <40.

### C7 — AI service contracts

| Service | Output | Env vars |
|---|---|---|
| Vector Search | Index `workspace.facilitylens_gold.facilitylens_facility_index` (delta_sync on `facilitylens_gold.facility_index_source`, embedding `databricks-gte-large-en` over `CONCAT_WS(' ', capability, procedure, equipment, description)`, PK `facility_pk`) | `VS_ENDPOINT_URL`, `VS_INDEX_NAME`, `VS_TOKEN` |
| MAS Supervisor | REST endpoint with sub-agents: `trust_agent({facility_id}) → score+evidence`, `referral_agent({query, state?}) → top-3 ranked by 0.6*trust + 0.4*similarity, Red excluded unless no alts`, `desert_agent({district, state}) → score+narrative` | `MAS_ENDPOINT_URL`, `MAS_TOKEN` |
| Genie Space | iframe URL | `GENIE_SPACE_ID`, `DATABRICKS_HOST` |
| AI/BI Dashboard | iframe/URL | `AIBI_DASHBOARD_URL` |

App fallback: if `MAS_ENDPOINT_URL` is unset or returns error, `agents.referral_query` calls VS directly.

### C8 — App schema (writes)

```sql
CREATE TABLE user_reviews (   -- in Lakebase, schema 'public' (after sync if needed) or app-owned
  review_id   TEXT PRIMARY KEY,
  facility_id TEXT NOT NULL,
  user_id     TEXT NOT NULL,
  action      TEXT NOT NULL,  -- 'note'|'shortlist'|'flag'|'override'|'verify'|'needs_fix'|'duplicate'
  value       TEXT,
  created_at  TIMESTAMP DEFAULT now()
);
```

### App module contract

| Module | Function | Contract |
|---|---|---|
| `app/db.py` | `get_conn()` | Returns psycopg2 connection; sets `search_path = public` (Lakebase target schema) after connect |
| `app/db.py` | `query_df(sql, params)` | Returns DataFrame |
| `app/db.py` | `query(sql, params)` | Returns `list[dict]` |
| `app/db.py` | `execute(sql, params)` | Commits write, no return |
| `app/agents.py` | `referral_query(query_text, state=None)` | Returns `{"results": [...], "source": "mas" \| "vector_search_fallback"}`. Each result: `{unique_id, name, address_city, address_stateOrRegion, overall_score, n_sources, geo_confidence, capability, match_reason}` |
| `app/agents.py` | `trust_query(facility_id)` | Returns MAS JSON or `{"error":..., "fallback":True}` |
| `app/agents.py` | `desert_query(district, state)` | Returns MAS JSON or `{"error":..., "fallback":True}` |
| `components/uncertainty_badge.py` | `make_badge(score, n_sources, geo_confidence, n_fields_populated)` | Returns `html.Span` with badge + tooltip |
| `components/facility_card.py` | `render(facility, trust=None)` | Returns `dbc.Card` with cited-evidence accordion |
| `components/genie_widget.py` | `render()` | Returns `html.Iframe` for Genie Space embed |

### Routes

`/` Trust Board · `/map` Map View · `/desert` Desert Analysis · `/referral` Referral Copilot · `/data-readiness` Data Readiness · `/my-work` My Work · `/facility/<id>` Facility Detail

### Uncertainty badge rules

| Badge | Condition |
|---|---|
| Green (High Trust) | `score >= 70 AND n_sources >= 2 AND geo_confidence = 'matched'` |
| Amber (Medium) | `score 40–69` OR `geo_confidence = 'ambiguous'` OR `n_sources = 1` |
| Red (Low Trust) | `score < 40` OR `n_sources = 0` OR `geo_confidence = 'unmatched'` |

Tooltip: `"Score: {score}/100 | {n_fields_populated}/5 fields | {n_sources} sources | Geo: {geo_confidence}"`

### App env contract

App reads (set via Databricks App env, populated from Lakebase resource binding + secrets):

```
PGHOST, PGDATABASE, PGUSER, PGPASSWORD, PGPORT
MAS_ENDPOINT_URL, MAS_TOKEN
VS_ENDPOINT_URL, VS_INDEX_NAME, VS_TOKEN
GENIE_SPACE_ID, DATABRICKS_HOST, AIBI_DASHBOARD_URL
```

`app/app.yaml` must enumerate all of the above; the current `DB_CONNECTION_STRING` placeholder needs replacing with explicit `PG*` bindings.

---

## Core Requirements (judges' rubric)

1. Run as a Databricks App on Free Edition.
2. Use the provided facility dataset.
3. Support a clear non-technical user workflow.
4. **Cite the underlying facility text** for every claim, score, or ranking — judges check this.
5. **Communicate uncertainty** — never present weak evidence as fact.
6. **Persist user actions** — notes, shortlists, flags, overrides, review decisions.

---

## Working Style

- **ADR for big decisions**: when scope is non-trivial, write an ADR in `docs/adr/` (context, decision, consequences) before implementing.
- **Use subagents**: parallelize independent research/build tasks across subagents rather than serializing.
- **One canonical version**: if you change a contract here (schema, formula, env var), update every doc/code site referenced in the table above. Drift kills hackathons.

---

## Code Conventions

- **Null handling**: always guard `col != 'null' AND TRIM(col) != '' AND col IS NOT NULL` in UC SQL.
- **Parameterized queries only** — never string-interpolate values into SQL.
- **Never infer null as zero** — `capacity = 'null'` ≠ `capacity = 0`.
- **Schema qualification**: in UC, fully-qualify with `workspace.facilitylens_{bronze|silver|gold}.<table>`. In Lakebase, rely on `search_path = public` or use `public.<table>`.
- **CLI**: always `--profile hackathon`.
- **API-first**: provision/manage Databricks resources via SDK or MCP, never the UI (see memory `feedback_api_first`).
- **Local SQL**: route through `databricks api post /api/2.0/sql/statements`; gRPC + sql-connector are blocked by corp TLS (see memory `feedback_sql_via_rest_api`).

### Canonical join patterns

Full SQL lives in `silver-design.md §4–§7`. For ad-hoc work, the joins in silver are:

- **Pincode → district**: `facilities.address_zipOrPostcode` → `facilitylens_silver.pincode_district_lookup.pincode` (one row per pincode, with `n_districts_for_pincode` for `geo_confidence`).
- **District → NFHS**: silver materializes `nfhs_district` (joined via `district_name_mapping` for renamed/typo cases) and exposes `nfhs_district` + `nfhs_state` columns on `facilities_enriched`. Downstream just reads them.
- **District → population**: `facilitylens_silver.district_population` keyed on the same `(nfhs_district, nfhs_state)` pair (after the same name mapping). Used by T2 only.

---

## What NOT To Do

- Do NOT show a score, ranking, or recommendation without the raw source text and uncertainty badge.
- Do NOT use NFHS-5 STRING columns for aggregation — only the DOUBLE indicators (silver-design §6 already filters).
- Do NOT join the pincode directory without deduplicating first — silver does this once in `pincode_district_lookup`.
- Do NOT trust `numberDoctors=1` for hospitals with `capacity > 200` — silver flags it via `consistency_flag`.
- Do NOT reference `cluster_id` or `cluster_size` downstream — silver drops the column (99% singletons, dead signal).
- Do NOT use string interpolation in SQL.
- Do NOT create Databricks resources via the UI — API-first, via SDK or MCP.

---

## Claude Code Skills

Key skills for this project:
- `databricks-lakebase`, `databricks-lakebase-provisioned` — Postgres setup + sync
- `databricks-apps`, `databricks-apps-python` — App deployment
- `databricks-dabs`, `databricks-bundles` — Asset Bundle (C8)
- `databricks-ai-functions` — `ai_classify`, `ai_extract`
- `databricks-vector-search` — VS endpoint + delta_sync index
- `databricks-agent-bricks` — KA + MAS supervisor
- `databricks-genie` — Genie Space
- `databricks-metric-views`, `databricks-aibi-dashboards` — analytics layer
- `databricks-pipelines`, `databricks-spark-declarative-pipelines` — DLT
- `databricks-dbsql`, `databricks-unity-catalog` — SQL + governance

Verify with: `databricks aitools version`

---

## Reference Docs

| File | Purpose |
|---|---|
| `docs/context/silver-design.md` | **Canonical** silver pipeline: drop-list, derivations, district mapping, join SQL |
| `docs/context/gold-design.md` | **Canonical** gold tables: schemas, trust formula, desert tier rules, VS source projection, build SQL |
| `docs/track1-plan.md` | **Track 1 (Trust Desk)** — UI scope + trust-formula justification |
| `docs/track2-plan.md` | **Track 2 (Desert Planner)** — UI scope + Census/NFHS strategy + tier framing |
| `docs/context/bronze-eda.md` | Column-level profile of bronze (canonical numbers) |
| `docs/context/bronze-structure.md` | JSON shapes, parse rates, per-column dictionary |
| `app/DESIGN_DOC.md` | Full design (architecture, schema, decisions, demo flow) — may lag behind track plans |
| `agent/DESIGN.md` | Vector Search + Agent Bricks (KA + MAS) implementation |
| `docs/adr/001-data-uniqueness-investigation.md` | EDA findings — basis for revised trust formula |
| `docs/adr/002-track1-facility-trust-desk.md` | Trust Desk ADR (superseded by `track1-plan.md`) |
| `docs/adr/003-track2-medical-desert-planner.md` | Desert Planner ADR (superseded by `track2-plan.md`) |
| `docs/adr/004-track3-referral-copilot.md` | Referral Copilot design |
| `docs/adr/005-track4-data-readiness-desk.md` | Data Readiness design |
| `docs/context/data-analysis.md` | _Archived_ — qualitative narrative still useful (free-text patterns, source provenance) |
| `docs/context/three-table-join-investigation.md` | _Archived_ — folded into silver-design.md §5+§7 |
| `docs/context/hackathon-challenge.md` | Original challenge brief + speaker notes |
| `docs/workspace-setup.md` | Connect to the shared workspace |
| `docs/devhub-recipe.md` | DevHub recipe + Claude Code prompt |
