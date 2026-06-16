"""Track 4 — Data Readiness Desk.

Three panels stacked vertically:

  1. Hero stats strip — silver row count, junk records, NFHS coverage gap, open flags.
  2. Column audit — read-only DataTable over `data_quality_report`.
  3. Flag inbox — facilities planners flagged on detail pages, with steward
     triage actions (Verify / Needs fix / Mark duplicate / Dismiss) writing
     back to `user_reviews`.
  4. Genie Space iframe — the long-tail "ask anything" panel.

Spec: docs/track4-plan.md.
"""
from __future__ import annotations

import os

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, dash_table, html, no_update

from db import current_user, dismiss_flag, query, write_review


# ──────────────────────────────────────────────────────────────────────────────
# Static reference data
# ──────────────────────────────────────────────────────────────────────────────

# Order to render audit rows. Mirrors gold-design.md §4.2 (capacity → … → junk).
_AUDIT_ORDER = [
    "capacity",
    "numberDoctors",
    "yearEstablished",
    "recency_of_page_update",
    "procedure (phantom)",
    "equipment (phantom)",
    "geo_resolution",
    "nfhs_district_attachment",
    "junk_records",
]

# Which downstream track relies on each column. Static — gold has 9 fixed rows
# and the dependency map doesn't change between refreshes.
_AFFECTS = {
    "capacity":                  "T1 trust, T2 supply",
    "numberDoctors":             "T1 trust, T2 supply",
    "yearEstablished":           "T1 digital activity",
    "recency_of_page_update":    "T1 digital activity",
    "procedure (phantom)":       "T3 referral text",
    "equipment (phantom)":       "T3 referral text",
    "geo_resolution":            "T2 desert geo, T3 distance",
    "nfhs_district_attachment":  "T2 health burden",
    "junk_records":              "all tracks (excluded at silver)",
}

GENIE_SAMPLE_QUESTIONS = [
    "How many facilities are missing capacity, broken down by state?",
    "Which 5 states have the lowest average trust score?",
    "How many private hospitals have numberDoctors = 1?",
    "What is the overlap between consistency-flagged facilities and Red-band facilities?",
]


# ──────────────────────────────────────────────────────────────────────────────
# Queries
# ──────────────────────────────────────────────────────────────────────────────

AUDIT_QUERY = "SELECT * FROM data_quality_report"

# Hero counters — kept as small SELECTs rather than one combined query so each
# stat fails / refreshes independently and there's no nested rewrite ambiguity.
# Junk count comes from the gold audit (the app's service principal doesn't
# necessarily have grants on the bronze schema, so we read the precomputed row
# from `data_quality_report` instead).
HERO_SILVER_QUERY = "SELECT COUNT(*) AS n FROM facilities_enriched"
HERO_JUNK_QUERY = (
    "SELECT true_missing_count AS n FROM data_quality_report "
    "WHERE column_name = 'junk_records'"
)
HERO_NFHS_GAP_QUERY = """
SELECT ROUND(100.0 *
       SUM(CASE WHEN nfhs_district IS NULL OR TRIM(nfhs_district) = '' THEN 1 ELSE 0 END)
       / COUNT(*), 1) AS pct
FROM facilities_enriched
"""

# Inbox: latest action per facility, only show those still at 'flag'.
# `MAX_BY(col, created_at)` lets us pull the originating flagger + note in one pass.
INBOX_QUERY = """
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
LIMIT 100
"""


# ──────────────────────────────────────────────────────────────────────────────
# Hero stats
# ──────────────────────────────────────────────────────────────────────────────

def _hero_stat(value, label, *, color="primary"):
    return dbc.Card(
        dbc.CardBody(
            [
                html.Div(value, className=f"display-6 fw-bold text-{color} mb-0"),
                html.Small(label, className="text-muted"),
            ]
        ),
        className="h-100 shadow-sm",
    )


def _hero_strip():
    silver_n = _scalar_int(HERO_SILVER_QUERY, "n")
    junk_n = _scalar_int(HERO_JUNK_QUERY, "n")
    nfhs_gap = _scalar_float(HERO_NFHS_GAP_QUERY, "pct")

    try:
        open_flags = len(query(INBOX_QUERY))
    except Exception:
        open_flags = 0

    return dbc.Row(
        [
            dbc.Col(_hero_stat(f"{silver_n:,}", "silver rows", color="success"), md=3),
            dbc.Col(_hero_stat(f"{junk_n:,}", "junk records (excluded)", color="secondary"), md=3),
            dbc.Col(_hero_stat(f"{nfhs_gap:.1f}%", "facilities with no NFHS attachment", color="warning"), md=3),
            dbc.Col(
                _hero_stat(
                    f"{open_flags}",
                    "planner flags awaiting review",
                    color="danger" if open_flags else "muted",
                ),
                md=3,
            ),
        ],
        className="g-2 mb-3",
    )


def _scalar_int(sql, key):
    try:
        rows = query(sql)
        if rows and rows[0].get(key) is not None:
            return int(float(rows[0][key]))
    except Exception:
        pass
    return 0


def _scalar_float(sql, key):
    try:
        rows = query(sql)
        if rows and rows[0].get(key) is not None:
            return float(rows[0][key])
    except Exception:
        pass
    return 0.0


# ──────────────────────────────────────────────────────────────────────────────
# Panel 1 — column audit
# ──────────────────────────────────────────────────────────────────────────────

def _audit_panel():
    rows = []
    try:
        raw = query(AUDIT_QUERY)
    except Exception as exc:
        return dbc.Alert(f"Could not load data_quality_report: {exc}", color="danger")

    by_name = {r.get("column_name"): r for r in raw}
    for col in _AUDIT_ORDER:
        r = by_name.get(col)
        if not r:
            continue
        pct = r.get("true_missing_pct") or 0
        rows.append(
            {
                "column_name":        r.get("column_name") or "",
                "true_missing_pct":   round(float(pct), 1),
                "consistency_issues": int(r.get("consistency_issues") or 0),
                "affects":            _AFFECTS.get(col, ""),
                "recommendation":     r.get("recommendation") or "",
            }
        )

    table = dash_table.DataTable(
        id="dr-audit-table",
        data=rows,
        columns=[
            {"name": "Column",          "id": "column_name"},
            {"name": "Missing %",       "id": "true_missing_pct", "type": "numeric"},
            {"name": "Consistency",     "id": "consistency_issues", "type": "numeric"},
            {"name": "Affects",         "id": "affects"},
            {"name": "Recommendation",  "id": "recommendation"},
        ],
        sort_action="native",
        page_size=15,
        style_table={"overflowX": "auto"},
        style_cell={
            "fontFamily": "Inter, sans-serif",
            "fontSize": "0.85rem",
            "padding": "8px",
            "whiteSpace": "normal",
            "height": "auto",
        },
        style_cell_conditional=[
            {"if": {"column_id": "column_name"},     "fontWeight": "600", "minWidth": "180px"},
            {"if": {"column_id": "true_missing_pct"}, "minWidth": "100px"},
            {"if": {"column_id": "consistency_issues"}, "minWidth": "110px"},
            {"if": {"column_id": "affects"},         "minWidth": "180px"},
            {"if": {"column_id": "recommendation"},  "color": "#4A5568"},
        ],
        style_header={"fontWeight": "600", "backgroundColor": "#F7FAFC"},
        style_data_conditional=[
            {"if": {"filter_query": "{true_missing_pct} > 60", "column_id": "true_missing_pct"},
             "backgroundColor": "#FFF5F5", "color": "#9B2C2C", "fontWeight": "600"},
            {"if": {"filter_query": "{true_missing_pct} >= 20 && {true_missing_pct} <= 60",
                    "column_id": "true_missing_pct"},
             "backgroundColor": "#FFFAF0", "color": "#9C4221"},
            {"if": {"filter_query": "{true_missing_pct} < 20", "column_id": "true_missing_pct"},
             "backgroundColor": "#F0FFF4", "color": "#276749"},
            {"if": {"filter_query": "{consistency_issues} > 0", "column_id": "consistency_issues"},
             "backgroundColor": "#FFFAF0", "color": "#9C4221", "fontWeight": "600"},
        ],
    )

    return dbc.Card(
        dbc.CardBody(
            [
                html.H5(
                    [html.I(className="fas fa-table me-2"), "Column audit"],
                    className="mb-1",
                ),
                html.P(
                    "Nine columns the dataset lies about by default. Each row shows how "
                    "often the column is missing, whether it contradicts itself, which "
                    "track depends on it, and what the app does about it.",
                    className="text-muted small mb-3",
                ),
                table,
            ]
        ),
        className="mb-3 shadow-sm",
    )


# ──────────────────────────────────────────────────────────────────────────────
# Panel 2 — flag inbox
# ──────────────────────────────────────────────────────────────────────────────

_BAND_COLOR = {"Green": "success", "Amber": "warning", "Red": "danger"}


def _band_chip(band):
    if not band:
        return dbc.Badge("No score", color="secondary", className="ms-1 fw-normal")
    return dbc.Badge(
        band,
        color=_BAND_COLOR.get(band, "secondary"),
        className="ms-1 fw-normal",
        pill=True,
    )


def _action_button(verb, review_id, facility_id, color, icon):
    return dbc.Button(
        [html.I(className=f"fas {icon} me-1"), verb.replace("_", " ").capitalize()],
        id={"type": "dr-action", "verb": verb, "review_id": review_id, "facility_id": facility_id},
        color=color,
        outline=True,
        size="sm",
        className="me-1",
    )


def _inbox_row(item):
    facility_pk = item.get("facility_id") or ""
    review_id = item.get("review_id") or ""
    name = item.get("facility_name") or "(unknown facility)"
    state = item.get("state") or "—"
    note = item.get("value") or ""
    flagger = item.get("user_id") or "—"
    when = str(item.get("created_at") or "")[:16]

    return dbc.ListGroupItem(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.A(html.Strong(name), href=f"/facility/{facility_pk}", target="_blank"),
                            _band_chip(item.get("band")),
                            html.Span(f" · {state}", className="text-muted small ms-1"),
                        ],
                        md=7,
                    ),
                    dbc.Col(
                        [
                            html.Small(f"flagged by {flagger}", className="text-muted d-block"),
                            html.Small(when, className="text-muted"),
                        ],
                        md=5,
                        className="text-end",
                    ),
                ],
                className="mb-1",
            ),
            html.Div(
                html.Em(f"“{note}”", className="text-dark") if note
                else html.Em("(no note)", className="text-muted"),
                className="small mb-2",
            ),
            html.Div(
                [
                    _action_button("verify",    review_id, facility_pk, "success", "fa-check"),
                    _action_button("needs_fix", review_id, facility_pk, "warning", "fa-wrench"),
                    _action_button("duplicate", review_id, facility_pk, "info",    "fa-clone"),
                    _action_button("dismiss",   review_id, facility_pk, "secondary", "fa-times"),
                ]
            ),
        ]
    )


def _render_inbox():
    try:
        rows = query(INBOX_QUERY)
    except Exception as exc:
        return dbc.Alert(f"Could not load inbox: {exc}", color="danger")

    if not rows:
        return dbc.Alert(
            [
                html.I(className="fas fa-inbox me-2"),
                "Inbox empty. Planner-flagged facilities show up here for triage.",
            ],
            color="success",
            className="mb-0",
        )
    return dbc.ListGroup([_inbox_row(r) for r in rows], flush=True)


def _inbox_panel():
    return dbc.Card(
        dbc.CardBody(
            [
                dbc.Row(
                    [
                        dbc.Col(
                            html.H5(
                                [html.I(className="fas fa-inbox me-2"), "Flag inbox"],
                                className="mb-0",
                            ),
                            md=8,
                        ),
                        dbc.Col(
                            dbc.Button(
                                [html.I(className="fas fa-sync-alt me-1"), "Refresh"],
                                id="dr-inbox-refresh",
                                color="outline-secondary",
                                size="sm",
                            ),
                            md=4,
                            className="text-end",
                        ),
                    ],
                    className="mb-1",
                ),
                html.P(
                    "Facilities planners flagged on detail pages. Triage clears the row "
                    "from the inbox; the audit trail lives in My Work.",
                    className="text-muted small mb-3",
                ),
                html.Div(_render_inbox(), id="dr-inbox-content"),
            ]
        ),
        className="mb-3 shadow-sm",
    )


# ──────────────────────────────────────────────────────────────────────────────
# Panel 3 — Genie
# ──────────────────────────────────────────────────────────────────────────────

def _genie_panel():
    space_id = os.getenv("GENIE_SPACE_ID", "")
    workspace_url = os.getenv(
        "DATABRICKS_HOST", "https://dbc-728fcaa0-4c43.cloud.databricks.com"
    ).rstrip("/")
    space_url = f"{workspace_url}/genie/rooms/{space_id}" if space_id else ""

    sample_chips = html.Div(
        [
            html.Small("Try asking:", className="text-muted me-2 d-block mb-1"),
            html.Ul(
                [html.Li(html.Code(q)) for q in GENIE_SAMPLE_QUESTIONS],
                className="small text-muted ps-3 mb-2",
            ),
        ],
    )

    if space_url:
        cta = dbc.Button(
            [html.I(className="fas fa-external-link-alt me-2"), "Open Genie Space"],
            href=space_url,
            target="_blank",
            color="primary",
        )
        # Workspace policy blocks `/genie/...` in cross-origin iframes (the app
        # runs on databricksapps.com; Genie sits on cloud.databricks.com), so we
        # link out instead of embedding. Same flow, one extra click.
        embed_note = html.Small(
            "Opens the curated `facilitylens-stewardship` Genie Space in a new "
            "tab. Embedding inline is blocked by Databricks workspace CSP.",
            className="text-muted",
        )
    else:
        cta = dbc.Alert(
            "Genie Space not configured (set GENIE_SPACE_ID env var).",
            color="warning",
            className="mb-0",
        )
        embed_note = None

    return dbc.Card(
        dbc.CardBody(
            [
                html.H5(
                    [html.I(className="fas fa-comment-dots me-2"), "Ask Genie"],
                    className="mb-1",
                ),
                html.P(
                    "Genie answers free-form questions in plain English over our silver "
                    "and gold tables (it can't read raw bronze). Use it for the long-tail "
                    "questions the audit table above doesn't pre-compute.",
                    className="text-muted small mb-2",
                ),
                sample_chips,
                cta,
                html.Div(embed_note, className="mt-2") if embed_note else None,
            ]
        ),
        className="mb-3 shadow-sm",
    )


# ──────────────────────────────────────────────────────────────────────────────
# Layout
# ──────────────────────────────────────────────────────────────────────────────

def layout():
    intro = html.Div(
        [
            html.Div("Audit the dataset and triage planner feedback", className="intro-title"),
            html.Div(
                [
                    "Three closed-loop panels: a 9-row column audit (missing %, "
                    "contradictions, downstream impact), a flag inbox that self-clears "
                    "when triaged, and a scoped Genie Space over silver + gold for the "
                    "long-tail \"how many private hospitals have ",
                    html.Code("numberDoctors=1"),
                    "?\" questions.",
                ],
                className="intro-rationale",
            ),
            html.Ol(
                [
                    html.Li("Read the 9-column audit — every row has a recommendation."),
                    html.Li("Triage planner-flagged facilities: verify, mark for fix, or dismiss."),
                    html.Li("Ask Genie a free-form question over silver + gold."),
                ]
            ),
            html.A(
                ["See audit rows + flag-inbox SQL →"],
                href="/methodology#data-readiness",
                className="intro-link",
            ),
        ],
        className="intro-card",
    )
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-database me-2"), "Data Readiness Desk"],
                className="mb-1",
            ),
            html.P(
                "How honest is the dataset, and what have your users caught? "
                "The audit tells you what is systematically broken; the inbox tells "
                "you what is empirically broken in the wild.",
                className="text-muted mb-3",
            ),
            intro,
            _hero_strip(),
            _audit_panel(),
            _inbox_panel(),
            _genie_panel(),
        ],
        fluid=True,
    )


# ──────────────────────────────────────────────────────────────────────────────
# Callbacks
# ──────────────────────────────────────────────────────────────────────────────

@callback(
    Output("dr-inbox-content", "children"),
    Input("dr-inbox-refresh", "n_clicks"),
    prevent_initial_call=True,
)
def _refresh_inbox(_):
    return _render_inbox()


@callback(
    Output("dr-inbox-content", "children", allow_duplicate=True),
    Input({"type": "dr-action", "verb": ALL, "review_id": ALL, "facility_id": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def _triage(_clicks):
    triggered = ctx.triggered_id
    if not triggered or not isinstance(triggered, dict):
        return no_update
    if not any(c for c in (_clicks or []) if c):
        return no_update

    verb = triggered.get("verb")
    review_id = triggered.get("review_id")
    facility_pk = triggered.get("facility_id")
    if not verb or not facility_pk:
        return no_update

    user = current_user()

    try:
        if verb == "dismiss":
            if review_id:
                dismiss_flag(review_id)
        elif verb in ("verify", "needs_fix", "duplicate"):
            write_review(
                facility_pk,
                user,
                verb,
                f"triaged-from-flag-inbox: {review_id or 'unknown'}",
            )
        else:
            return no_update
    except Exception as exc:
        return dbc.Alert(f"Triage failed: {exc}", color="danger")

    return _render_inbox()
