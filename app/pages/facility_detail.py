import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output, State, no_update, ctx

from components.facility_card import render as render_card
from db import query, write_review, current_user

FACILITY_QUERY = """
SELECT f.*, t.overall_score, t.band, t.n_sources, t.n_distinct_domains,
       t.n_fields_populated_key, t.evidence_summary,
       t.domain_diversity_score, t.completeness_score, t.text_specificity_score,
       t.digital_activity_score, t.authoritative_source_bonus,
       t.consistency_flag
FROM facilities_enriched f
LEFT JOIN trust_scores t ON f.facility_pk = t.facility_pk
WHERE f.facility_pk = %s
"""


def layout(facility_pk):
    return dbc.Container(
        [
            dbc.Button(
                [html.I(className="fas fa-arrow-left me-2"), "Back to results"],
                href="/",
                color="link",
                className="mb-3 ps-0",
            ),
            html.H4("Inspect Evidence", className="mb-1"),
            html.P(
                "Review the raw data behind this facility's confidence score. "
                "Decide whether to shortlist, flag for review, or add a planning note.",
                className="text-muted mb-3",
            ),
            dcc.Store(id="facility-id-store", data=facility_pk),
            dcc.Loading(html.Div(id="facility-detail-content"), type="circle", color="#2B6CB0"),
            html.Hr(className="my-3"),
            html.H5("Data Confidence Breakdown", className="mb-2"),
            dcc.Loading(
                html.Div(id="score-breakdown"),
                type="dot",
                color="#2B6CB0",
            ),
            html.Hr(className="my-3"),
            html.H5("Add Note / Action", className="mb-2"),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Textarea(
                            id="note-input",
                            placeholder="Enter your note or override rationale...",
                            style={"height": "80px"},
                        ),
                        md=8,
                    ),
                    dbc.Col(
                        [
                            dbc.Button(
                                "Save Note",
                                id="btn-save-note",
                                color="primary",
                                className="mb-1 w-100",
                            ),
                            dbc.Button(
                                "Add to Shortlist",
                                id="btn-shortlist",
                                color="success",
                                className="mb-1 w-100",
                            ),
                            dbc.Button(
                                "Flag for Review",
                                id="btn-flag",
                                color="danger",
                                className="w-100",
                            ),
                        ],
                        md=4,
                    ),
                ]
            ),
            html.Div(id="action-feedback", className="mt-2"),
        ],
        fluid=True,
    )


def _score_breakdown_bars(trust):
    if not trust:
        return html.Em("No trust score computed.", className="text-muted")

    components = [
        ("Domain Diversity (25%)", trust.get("domain_diversity_score", 0)),
        ("Completeness (20%)", trust.get("completeness_score", 0)),
        ("Claim Specificity (20%)", trust.get("claim_specificity_score", 0)),
        ("Digital Activity (15%)", trust.get("digital_activity_score", 0)),
        ("Source Count (10%)", trust.get("source_count_score", 0)),
        ("Text Quality (5%)", trust.get("text_quality_score", 0)),
        ("Cluster Corroboration (5%)", trust.get("cluster_score", 0)),
    ]

    bars = []
    for label, val in components:
        try:
            pct = int(float(val or 0) * 100)
        except (TypeError, ValueError):
            pct = 0
        bars.append(
            dbc.Row(
                [
                    dbc.Col(html.Small(label), md=4),
                    dbc.Col(
                        dbc.Progress(value=pct, max=100, className="mb-1"),
                        md=7,
                    ),
                    dbc.Col(html.Small(f"{pct}%"), md=1),
                ],
                className="mb-1",
            )
        )

    if trust.get("consistency_flag"):
        bars.append(
            dbc.Alert(
                [html.I(className="fas fa-exclamation-triangle me-2"),
                 "Consistency issue: high capacity with very few doctors reported"],
                color="warning",
                className="mt-2 py-2",
            )
        )

    return html.Div(bars)


def _split_facility_trust(row):
    trust_keys = {
        "overall_score", "band", "n_sources", "n_distinct_domains",
        "n_fields_populated_key", "evidence_summary",
        "domain_diversity_score", "completeness_score", "text_specificity_score",
        "digital_activity_score", "authoritative_source_bonus", "consistency_flag",
    }
    facility = {k: v for k, v in row.items() if k not in trust_keys}
    trust = {k: row.get(k) for k in trust_keys}
    if trust.get("overall_score") is None:
        trust = None
    return facility, trust


@callback(
    Output("facility-detail-content", "children"),
    Output("score-breakdown", "children"),
    Input("facility-id-store", "data"),
)
def _load_facility(facility_pk):
    if not facility_pk:
        return dbc.Alert("No facility selected.", color="warning"), ""
    try:
        rows = query(FACILITY_QUERY, (facility_pk,))
    except Exception as exc:
        print(f"[facility_detail] Error: {exc}")
        return dbc.Alert([html.I(className="fas fa-exclamation-circle me-2"), "Unable to load facility details."], color="warning"), ""
    if not rows:
        return dbc.Alert(f"Facility {facility_pk} not found.", color="warning"), ""
    facility, trust = _split_facility_trust(rows[0])
    return render_card(facility, trust), _score_breakdown_bars(trust or {})


@callback(
    Output("action-feedback", "children"),
    Output("note-input", "value"),
    Input("btn-save-note", "n_clicks"),
    Input("btn-shortlist", "n_clicks"),
    Input("btn-flag", "n_clicks"),
    State("note-input", "value"),
    State("facility-id-store", "data"),
    prevent_initial_call=True,
)
def _record_action(_n_note, _n_short, _n_flag, note, facility_pk):
    triggered = ctx.triggered_id
    if not triggered or not facility_pk:
        return no_update, no_update

    action = {
        "btn-save-note": "note",
        "btn-shortlist": "shortlist",
        "btn-flag": "flag",
    }.get(triggered)
    if not action:
        return no_update, no_update

    if action == "note" and not (note or "").strip():
        return dbc.Alert("Add a note before saving.", color="warning"), no_update

    try:
        write_review(facility_pk, current_user(), action, (note or "").strip() or None)
    except Exception as exc:
        return dbc.Alert(f"Save failed: {exc}", color="danger"), no_update

    label = {"note": "Note saved", "shortlist": "Added to shortlist", "flag": "Flagged for review"}[action]
    new_note = "" if action == "note" else no_update
    return dbc.Alert(label, color="success", duration=2500), new_note
