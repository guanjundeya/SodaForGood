# Track 4 Plan — Data Readiness Desk

**Last updated:** 2026-06-16
**Reads from:** `docs/context/gold-design.md §4` (the `data_quality_report` schema is canonical there), `silver-design.md` (silver foundation), `track1-plan.md` and `track2-plan.md` (downstream consumers of the audit).
**Depends on:**

- `facilitylens_gold.data_quality_report` — already built (`scripts/gold/03_data_quality_report.sql`, ~9 rows).
- `facilitylens_gold.user_reviews` — already built; the action enum gains no new values for T4 (`flag` / `verify` / `needs_fix` / `duplicate` are already documented in the gold-design DDL comment).
- `facilitylens_silver.facilities_enriched` — used to hydrate the flag inbox (facility name, state, current trust band).
- A Genie Space provisioned against `workspace.facilitylens_silver` + `workspace.facilitylens_gold` (the silver foundation is what stewards want to ask questions against). New external dependency — provisioned via `databricks-genie` skill, not the UI.

**Compatible with T1, T2, T3 by construction.** No silver/gold table is renamed or extended for this track.

---

## 1. The user and the question

The first three tracks have one user — a Virtue Foundation **planner** asking "where do I send the surgical team / the patient?". T4's user is different. It's the **data steward**: the engineer or analyst who owns the FacilityLens pipeline and answers a different question:

> **"Is this dataset honest enough to act on, and where should I spend my next hour fixing it?"**

That question splits cleanly into three sub-questions:

1. **What does the data lie about by default?** — column-level missingness, phantom arrays, internal contradictions. This is the audit half of the page.
2. **What have my users caught that the audit missed?** — when a planner clicks "Flag" on a facility detail page, that signal disappears unless we surface it. This is the inbox half of the page.
3. **What do I want to ask right now that we didn't pre-compute?** — "how many private hospitals report numberDoctors=1 in Maharashtra?", "which states have the worst geo_confidence?". This is the Genie half of the page.

Three answers, one screen. Same posture as T1–T3: cite, communicate uncertainty, persist actions — just oriented at the steward instead of the planner.

### What's novel here

Most "data quality dashboards" stop at metrics — bars and percentages of missing values. We add two things they almost never do:

- **The flag inbox is a closed loop.** Planner-flagged records show up here as a triage list with `Verify` / `Mark needs fix` / `Mark duplicate` / `Dismiss` actions that write back to the same `user_reviews` table. The audit table tells the steward what's *systematically* broken; the inbox tells them what's *empirically* broken in the wild. Industry tools usually treat user feedback and column metrics as separate systems.
- **Genie is the escape hatch, not the centerpiece.** The audit + inbox pre-compute the questions we already know matter. Genie covers the long tail. We deliberately do **not** make the page Genie-first — Genie is brittle (sample-query selection drives accuracy), and a hackathon demo lives or dies on the deterministic surface working.

Everything else (DataTable + iframe) is conventional. The wins are scoping, not architecture.

---

## 2. What we deliver — one screen, three panels

A steward does this in **under 2 minutes**:

1. Lands on `/data-readiness`. Hero strip up top says how many rows are healthy, how many fall short, how many user flags are open.
2. Skims the **column audit** table — 9 rows, sorted by demo-worthiness. Each row carries `true_missing_pct`, a recommendation string, and a permanent link to where the column is materialized.
3. Looks at the **flag inbox** — facilities planners flagged. Triages with Verify / Needs fix / Mark duplicate / Dismiss.
4. (Optional) Opens the **Genie panel** below the fold to ask a one-off question.

Three panels, no nested filters, no facets. The audit is read-only; the inbox is the only writable surface.

### 2.1 Layout

```
┌─────────────────────────────────────────────────────────────────────┐
│  📊 Data Readiness Desk                                             │
│  How honest is the dataset, and what have my users caught?          │
├─────────────────────────────────────────────────────────────────────┤
│  [ 9,863 ]   [ 118 ]    [ 12% ]      [ 7 open ]                     │
│   silver      junk       no NFHS      planner flags                 │
│   rows        records    attachment   awaiting review               │
├─────────────────────────────────────────────────────────────────────┤
│  Column audit — what the data lies about by default                 │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │ column                  missing %  consistency  recommendation│   │
│  │ capacity                75.0%      0            Use only…    │   │
│  │ numberDoctors           64.0%      68           `1` is often…│   │
│  │ yearEstablished         52.0%      0            Treat as…    │   │
│  │ recency_of_page_update  65.0%      0            Strong fresh…│   │
│  │ procedure (phantom)     11.0%      0            Don't render…│   │
│  │ equipment (phantom)     27.7%      0            Filter empty…│   │
│  │ geo_resolution           4.4%      516          Show geo_…   │   │
│  │ nfhs_district_attachment 12.0%     0            ~12% have no…│   │
│  │ junk_records             1.2%      0            Excluded at…  │   │
│  └─────────────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────────────┤
│  Flag inbox — what your users caught                                │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │ when    facility               flagged by    note    actions │   │
│  │ 2d ago  Apollo Andheri (Green) jane@vf.org   "1 doc, 1200…" │   │
│  │         [ Verify ] [ Needs fix ] [ Mark dup ] [ Dismiss ]   │   │
│  │ 5d ago  …                                                    │   │
│  └─────────────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────────────┤
│  Ask Genie — for the long tail                                      │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │  [ embedded Genie iframe ]                                   │   │
│  │                                                              │   │
│  │  Try: "How many private hospitals have numberDoctors=1?"    │   │
│  │       "Which 5 states have the lowest avg trust?"           │   │
│  └─────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.2 Panel 1 — column audit (read-only)

Pure DataTable view of `workspace.facilitylens_gold.data_quality_report`. One row per problem column, ordered as in `gold-design.md §4.2` (capacity → numberDoctors → yearEstablished → recency → procedure → equipment → geo_resolution → nfhs_district_attachment → junk_records). Five visible columns:

| Column | Source | Display |
|---|---|---|
| `column_name` | gold | bold, with a "(phantom)" / "(geo)" suffix where applicable |
| `true_missing_pct` | gold | colored badge — Green ≤ 20%, Amber 20–60%, Red > 60% |
| `consistency_issues` | gold | integer count; rendered as a chip when > 0 |
| `recommendation` | gold | verbatim string; small, muted |
| `Affects` | derived in app | static label per row mapping the column to which track relies on it (T1 / T2 / T3) — gives the steward a fast "what does this break" cue |

**No live recompute.** The gold table refreshes whenever `scripts/gold/03_data_quality_report.sql` is rerun. The page just reads.

The `Affects` column is the only piece not already in gold — it's a static dict in `app/pages/data_readiness.py`. Hard-coding is fine because the audit row count is fixed at 9 and each row's downstream dependency doesn't change frequently.

### 2.3 Panel 2 — flag inbox (writable)

Pulls from `user_reviews` filtered to actions in `('flag', 'needs_fix', 'duplicate', 'verify')`, joined to `facilities_enriched` for facility name + state + current trust band. Sorted by `created_at DESC`, paginated at 20.

Schema of one inbox row:

```python
{
    "review_id":       str,
    "facility_id":     str,
    "facility_name":   str,        # from join
    "state":           str,        # from join (address_stateOrRegion)
    "band":            str,        # from join via trust_scores
    "user_id":         str,
    "action":          str,        # current state of the row
    "value":           str | None, # planner's free-text note
    "created_at":      datetime,
}
```

#### Action lifecycle

A flag starts as `'flag'` (written by the planner from the facility detail page). The steward picks one of four next states, all of which write a **new** `user_reviews` row (we never UPDATE — append-only audit trail):

| Steward action | New `action` | Meaning |
|---|---|---|
| **Verify** | `'verify'` | Steward looked at the source, the flag was wrong; the data is fine as-is. |
| **Needs fix** | `'needs_fix'` | Flag is real; bronze/silver upstream needs a fix. |
| **Mark duplicate** | `'duplicate'` | This record duplicates another `unique_id`. |
| **Dismiss** | _(delete the original `flag` row)_ | Planner flagged in error, no audit trail needed. |

Inbox semantics: the inbox **only shows facilities where the latest action for `(facility_id, *)` is still `flag`**. Once a steward writes a `verify` / `needs_fix` / `duplicate` row for the same facility, the flag drops out of the inbox automatically (the SQL filter `latest action = 'flag'` is one window function; no schema change). Dismiss is the single destructive path — it deletes the original flag row (`db.delete_review`), so the facility disappears entirely.

This keeps the page simple (no "resolved" tab — the audit trail is the My Work page, which already shows everything per-user) and keeps the SQL deterministic.

#### Counter on the hero strip

`{N} open` — the count of open flags (i.e. the inbox row count). Drives the "open flags" stat at the top of the page.

### 2.4 Panel 3 — Genie link-out

We initially planned to embed Genie via `<iframe>`, but the workspace's frame-ancestors policy blocks rendering `cloud.databricks.com/genie/*` inside a Databricks App (the app runs on `databricksapps.com` — different origin). Rather than chase a workspace-admin CSP exemption, the panel renders an "Open Genie Space" button that opens the curated space in a new tab. Same flow, one extra click. The fallback is fail-soft: if `GENIE_SPACE_ID` is unset the panel renders a placeholder and the rest of the page works fine.

We add one piece of static UX above the iframe — a small "Try asking…" card with 4 sample questions. These are display-only; they don't auto-fill Genie. The point is to coach a steward on what the space is good at:

1. "How many facilities are missing capacity, broken down by state?"
2. "Which 5 states have the lowest average trust score?"
3. "How many private hospitals have `numberDoctors = 1`?"
4. "What's the overlap between consistency-flagged facilities and Red-band facilities?"

Each is intentionally a question the audit table doesn't answer directly. They're the "long tail" justification.

#### Genie Space scope

The Genie Space is provisioned over **silver + gold tables only** — never bronze. Reasoning: stewards want to ask questions against the cleaned, joined view (same as the rest of the app). Bronze is read-only source-of-truth and doesn't have the joins. Tables exposed:

- `workspace.facilitylens_silver.facilities_enriched`
- `workspace.facilitylens_silver.nfhs_district`
- `workspace.facilitylens_silver.district_population`
- `workspace.facilitylens_gold.trust_scores`
- `workspace.facilitylens_gold.district_desert_scores`
- `workspace.facilitylens_gold.data_quality_report`

Curated instructions for the Space (one short paragraph): "FacilityLens is a healthcare facility audit. `band` is the canonical Green/Amber/Red trust label. `consistency_flag = TRUE` means the row contradicts itself. `geo_confidence` is matched/ambiguous/unmatched. NFHS-5 health indicators have trailing whitespace — always TRIM before comparing." — gives Genie enough context to disambiguate without becoming load-bearing.

We seed 4–6 sample queries (the ones from §2.4 plus 2 Track-2 desert-tier questions) and stop there. Genie quality drops fast as sample queries multiply with conflicting joins.

---

## 3. AI capabilities — one mandatory model, nothing else

| Capability | Where | Why this, why not more |
|---|---|---|
| **Genie Space** over silver + gold | New: `facilitylens-stewardship` Genie space scoped per §2.4 | Long-tail steward questions. Plain-English → SQL is the only AI surface T4 needs; the audit is pre-computed. |
| **NOT used: MAS supervisor** | — | The page is read-mostly with simple writes. No multi-step orchestration needed; direct Genie iframe is symmetric with how T1/T2/T3 read silver/gold via `app/db.py`. |
| **NOT used: AI/BI dashboard** | — | The trust board + desert page already cover the visual KPIs (band distribution, NFHS coverage). Building a dashboard would repackage what exists. Dropped from scope (Option C in design discussion). |
| **NOT used: LLM-judged data quality** | — | `ai_classify` over 10K facilities to score data quality is interesting but burns demo time. The 9-row audit is honest enough; user flags catch the rest. |

Net AI surface: **one Genie iframe**. If Genie provisioning hits a wall, the page degrades gracefully — the static panels still tell the data-readiness story.

---

## 4. Silver — no changes

T4 reads silver only for the inbox join. Nothing new is materialized. `facilities_enriched` already exposes `name`, `address_stateOrRegion`, and the join key `facility_pk`.

---

## 5. Gold — `data_quality_report` already shipped, no other table touched

The audit table is already built (`scripts/gold/03_data_quality_report.sql`, ~9 rows). T4 makes **no schema changes** — the page is purely a consumer.

What we explicitly do not add to gold:

- No `flag_summary` aggregation table. The inbox query is small (≤ 100 open flags realistically) and cheap; pre-aggregation buys nothing.
- No `data_quality_history` time-series. The hackathon demo is one snapshot; rerun the audit script if numbers drift.
- No new `user_reviews` action values. The four T4-relevant actions (`flag`, `verify`, `needs_fix`, `duplicate`) are already in the documented enum.

### 5.1 The one inbox query (lives in `app/pages/data_readiness.py`)

```sql
WITH latest_per_facility AS (
  SELECT facility_id,
         MAX_BY(action, created_at)     AS latest_action,
         MAX_BY(review_id, created_at)  AS latest_review_id,
         MAX_BY(user_id, created_at)    AS flagger,
         MAX_BY(value, created_at)      AS note,
         MAX(created_at)                AS flagged_at
  FROM user_reviews
  WHERE action IN ('flag', 'verify', 'needs_fix', 'duplicate')
  GROUP BY facility_id
)
SELECT l.latest_review_id AS review_id,
       l.facility_id,
       l.flagger AS user_id,
       l.note AS value,
       l.flagged_at AS created_at,
       fe.name AS facility_name,
       fe.address_stateOrRegion AS state,
       ts.band
FROM latest_per_facility l
LEFT JOIN facilities_enriched fe ON fe.facility_pk = l.facility_id
LEFT JOIN trust_scores ts        ON ts.facility_pk = l.facility_id
WHERE l.latest_action = 'flag'
ORDER BY l.flagged_at DESC
LIMIT 100;
```

`MAX_BY(col, created_at)` gives us the single newest non-flag-resolution per facility without a self-join. The `WHERE l.latest_action = 'flag'` filter is what makes the inbox **self-clearing** — once a steward writes `verify`/`needs_fix`/`duplicate`, that becomes the latest action and the row drops out.

### 5.2 The one writeback path

Steward triage actions reuse `db.write_review(facility_pk, user_id, action, value)`. The `value` field carries a small JSON-ish marker so that user_reviews stays one canonical schema:

```
action='verify',     value='triaged-from-flag-inbox: <original flagger user_id>'
action='needs_fix',  value='triaged-from-flag-inbox: <original flagger user_id>'
action='duplicate',  value='triaged-from-flag-inbox: <original flagger user_id>'
```

Dismiss path: `db.delete_review(review_id, user_id)` — but with `user_id = current_user()` (the steward, not the original flagger). To make that work without changing the delete contract we add a one-line helper `db.dismiss_flag(review_id)` that deletes by `review_id` only (used solely from the inbox; not exposed elsewhere).

---

## 6. Runtime — `app/pages/data_readiness.py`, plain Dash callbacks

No new module like `agents.py`. T4 is a pure page — DataTables, callbacks, three SQL queries.

```python
def layout():
    # Hero stats + 3 panels stacked vertically.

@callback(Output("dr-audit-table", "data"), Input("url", "pathname"))
def _load_audit(_):
    return query("SELECT * FROM data_quality_report ORDER BY ... ")

@callback(Output("dr-inbox", "children"), Input("dr-inbox-refresh", "n_clicks"))
def _load_inbox(_):
    return _render_inbox(query(INBOX_QUERY))

@callback(
    Output("dr-inbox", "children", allow_duplicate=True),
    Input({"type": "dr-action", "id": ALL, "verb": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def _triage(_clicks):
    triggered = ctx.triggered_id   # {'type': 'dr-action', 'id': review_id, 'verb': 'verify'}
    ...
    return _render_inbox(query(INBOX_QUERY))
```

The hero stats fan out into three small SELECTs; we run them sequentially (hero is cheap) rather than parallelizing. Page first-paint target ≤ 500ms; the existing `app/db.py` TTL cache absorbs duplicate hits when the steward refreshes.

### 6.1 Latency budget

| Step | Time |
|---|---:|
| Audit table SELECT (9 rows from gold) | ~50 ms |
| Inbox SELECT (≤ 100 rows, 1 join) | ~100 ms |
| Hero stats (3 small SELECTs) | ~150 ms |
| Genie iframe load (async, off-thread) | parallel |
| Dash callback overhead | ~50 ms |
| **Total to interactive** | **~350 ms** |

Comfortably under the 1-second target. Genie iframe load is irrelevant because it doesn't block the rest of the page.

---

## 7. Persistence

Reuses `user_reviews` (gold-design `§C8`). No schema change.

| Action | `user_reviews.action` | When |
|---|---|---|
| Verify (flag was wrong) | `'verify'` | Steward looked, data is fine. |
| Needs fix | `'needs_fix'` | Flag is real, upstream fix required. |
| Mark duplicate | `'duplicate'` | Record duplicates another `unique_id`. |
| Dismiss | _(delete original `flag` row)_ | Planner flag was noise. |

The `value` field carries `'triaged-from-flag-inbox: <original flagger>'` so the My Work page (which is per-user) shows the steward's full audit trail with context.

---

## 8. Wiring into the rest of the app

- **Nav.** Add T4 to `NAV_ITEMS` in `app/app.py` between "Referral Copilot" and "My Work" — `data-database` icon, label "Data Readiness".
- **Route.** `/data-readiness` is already wired in `display_page` (currently to the stub); we just keep that mapping.
- **Methodology page.** The `ROADMAP` block in `methodology.py` currently says T4 is "scoped on the roadmap"; rewrite it to describe T4 as shipped and update the lineage diagram so "Genie Space (T4, scoped)" reads as live.
- **CLAUDE.md.** Update the routes table and the "App fallback" notes to reflect T4 shipping and Genie env vars being load-bearing (was previously deferred). Bump the "Coming soon" alert wording.

---

## 9. Build order (T4, solo, ~3 hours)

Assumes silver + gold (T1, T2, T3) already built per `silver-design.md` and `gold-design.md`.

| # | Step | Time |
|---|---|---:|
| 1 | Genie Space — provision via SDK against silver + gold tables. Add curated instructions + 4–6 sample queries. Capture `GENIE_SPACE_ID`. | 30 min |
| 2 | App — implement audit table panel (read-only DataTable from `data_quality_report`). | 30 min |
| 3 | App — implement inbox query + render (the §5.1 SQL + Dash list). | 45 min |
| 4 | App — wire Verify / Needs fix / Mark duplicate / Dismiss callbacks to `db.write_review` + `db.dismiss_flag`. | 30 min |
| 5 | App — hero stats strip (3 SELECTs). | 15 min |
| 6 | App — Genie panel + sample-question card. Set `GENIE_SPACE_ID` in `app.yaml`. | 15 min |
| 7 | App — add T4 to nav, retire the "coming soon" alert. | 5 min |
| 8 | Docs — update `methodology.py` roadmap block, `CLAUDE.md` routes/contract, this file's build-order check-marks. | 15 min |
| 9 | Manual end-to-end: flag a facility from `/facility/<id>`, see it appear in inbox, triage it, see it disappear, check My Work for the audit row. | 30 min |

**Total:** ~3 hours.

---

## 10. Deferred until v2 (or user testing demands them)

- **AI/BI dashboard.** Visual KPIs (band distribution, NFHS coverage). Moved out of scope — T1 / T2 already cover the visual story. Reconsider only if judges specifically reward dashboard surface area.
- **Time-series of data quality.** "How did missing-capacity rate evolve since last refresh?" — interesting, but the audit is single-snapshot in this demo. Add when a daily job lands.
- **Bulk triage.** Today the steward processes flags one by one. If inbox volume grows, add a "select all → mark duplicate" pattern. Trivial DataTable work.
- **Direct upstream fix.** "Mark needs_fix" today is just a label. A v2 could push the row into a Lakebase `pipeline_issues` queue or open a Linear ticket. Out of scope; Lakebase isn't otherwise wired.
- **Per-state filter on the inbox.** With ≤ 100 open flags it's clutter. Add when volume forces it.
- **LLM-summarized flag clusters.** "5 facilities flagged for 'doctor count looks wrong' — likely one root cause." Genuinely useful at scale, but the demo dataset is too small for clusters.
- **Genie chat history persistence.** Out-of-the-box Genie iframe is per-session. Not blocking.

---

## 11. What NOT to do

- Do **not** show a flag in the inbox without joining to `facilities_enriched` — the steward needs name + state to triage. A bare `facility_id` is unactionable.
- Do **not** treat `verify` / `needs_fix` / `duplicate` as mutually exclusive in `user_reviews`. They're append-only audit rows; the inbox just reads the latest.
- Do **not** hard-code Genie sample queries that depend on future schema additions — keep them grounded in columns that exist today.
- Do **not** put bronze tables in the Genie scope. Stewards already have notebook access if they need raw bronze; the curated story lives at silver/gold.
- Do **not** block the page on Genie iframe load — render the audit + inbox first, let the iframe fill in async.
