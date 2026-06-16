"""Facility detail (T1) — `/facility/<facility_pk>`

Per `docs/track1-plan.md §2.2`. Implements the 6-section layout end-to-end:
header → why-this-score → consistency banner → description → claims →
sources → activity. The page also exposes a small action panel
(shortlist / flag / note) that writes to `user_reviews`.
"""
import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, ctx, dcc, html, no_update

from components.facility_card import render as render_card
from db import current_user, query, write_review

FACILITY_QUERY = """
SELECT f.facility_pk,
       f.name,
       f.facilityTypeId,
       f.operatorTypeId,
       f.address_city,
       f.address_stateOrRegion,
       f.address_zipOrPostcode,
       f.description,
       f.capability_clean,
       f.procedure_clean,
       f.equipment_clean,
       f.specialties_clean,
       f.specialty_tags,
       f.numberDoctors,
       f.capacity,
       f.yearEstablished,
       f.geo_confidence,
       f.source_links_clean,
       t.overall_score, t.band, t.n_sources, t.n_distinct_domains,
       t.n_fields_populated_key, t.evidence_summary,
       t.domain_diversity_score, t.completeness_score, t.text_specificity_score,
       t.digital_activity_score, t.authoritative_source_bonus,
       t.consistency_flag
FROM facilities_enriched f
LEFT JOIN trust_scores t ON f.facility_pk = t.facility_pk
WHERE f.facility_pk = %s
"""

ACTIVITY_QUERY = """
SELECT user_id, action, value, created_at
FROM user_reviews
WHERE facility_id = %s
ORDER BY created_at DESC
LIMIT 25
"""


def layout(facility_pk):
    return dbc.Container(
        [
            dbc.Button(
                [html.I(className="fas fa-arrow-left me-2"), "Back to Trust Desk"],
                href="/",
                color="link",
                className="mb-2 ps-0",
            ),
            dcc.Store(id="facility-id-store", data=facility_pk),
            dbc.Row(
                [
                    dbc.Col(
                        dcc.Loading(
                            html.Div(id="facility-detail-content"),
                            type="circle",
                            color="#2B6CB0",
                        ),
                        md=8,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Take action", className="mb-3"),
                                    html.P(
                                        "Persist your decisions so they show up in My Work.",
                                        className="small text-muted mb-3",
                                    ),
                                    dbc.Button(
                                        [html.I(className="fas fa-star me-1"), "Add to shortlist"],
                                        id="btn-shortlist",
                                        color="success",
                                        size="sm",
                                        className="w-100 mb-2",
                                    ),
                                    dbc.Button(
                                        [html.I(className="fas fa-flag me-1"), "Flag for review"],
                                        id="btn-flag",
                                        color="danger",
                                        size="sm",
                                        outline=True,
                                        className="w-100 mb-2",
                                    ),
                                    dbc.Button(
                                        [
                                            html.I(className="fas fa-paper-plane me-1"),
                                            "Refer this patient elsewhere",
                                        ],
                                        id="btn-refer-elsewhere",
                                        href=f"/referral?from_facility={facility_pk}",
                                        color="primary",
                                        size="sm",
                                        outline=True,
                                        className="w-100 mb-3",
                                    ),
                                    html.Hr(),
                                    html.Label("Add a planning note", className="small fw-bold mb-1"),
                                    dbc.Textarea(
                                        id="note-input",
                                        placeholder="What did you observe? Any verification done?",
                                        style={"height": "100px"},
                                        className="mb-2",
                                    ),
                                    dbc.Button(
                                        "Save note",
                                        id="btn-save-note",
                                        color="primary",
                                        size="sm",
                                        className="w-100",
                                    ),
                                    html.Div(id="action-feedback", className="mt-2"),
                                ]
                            ),
                            className="sticky-top shadow-sm",
                            style={"top": "1rem"},
                        ),
                        md=4,
                    ),
                ]
            ),
        ],
        fluid=True,
    )


_TRUST_KEYS = {
    "overall_score", "band", "n_sources", "n_distinct_domains",
    "n_fields_populated_key", "evidence_summary",
    "domain_diversity_score", "completeness_score", "text_specificity_score",
    "digital_activity_score", "authoritative_source_bonus", "consistency_flag",
}


def _split_facility_trust(row):
    facility = {k: v for k, v in row.items() if k not in _TRUST_KEYS}
    trust = {k: row.get(k) for k in _TRUST_KEYS}
    if trust.get("overall_score") is None:
        trust = None
    return facility, trust


@callback(
    Output("facility-detail-content", "children"),
    Input("facility-id-store", "data"),
)
def _load_facility(facility_pk):
    if not facility_pk:
        return dbc.Alert("No facility selected.", color="warning")
    try:
        rows = query(FACILITY_QUERY, (facility_pk,))
    except Exception as exc:
        print(f"[facility_detail] Error: {exc}")
        return dbc.Alert(
            [html.I(className="fas fa-exclamation-circle me-2"),
             "Unable to load facility details."],
            color="warning",
        )
    if not rows:
        return dbc.Alert(f"Facility {facility_pk} not found.", color="warning")

    activity = []
    try:
        activity = query(ACTIVITY_QUERY, (facility_pk,))
    except Exception as exc:
        print(f"[facility_detail] Activity error: {exc}")

    facility, trust = _split_facility_trust(rows[0])
    return render_card(facility, trust, activity=activity)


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

    action = {"btn-save-note": "note", "btn-shortlist": "shortlist", "btn-flag": "flag"}.get(triggered)
    if not action:
        return no_update, no_update

    if action == "note" and not (note or "").strip():
        return dbc.Alert("Add a note before saving.", color="warning", duration=3000), no_update

    try:
        write_review(facility_pk, current_user(), action, (note or "").strip() or None)
    except Exception as exc:
        return dbc.Alert(f"Save failed: {exc}", color="danger", duration=4000), no_update

    label = {
        "note": "Note saved",
        "shortlist": "Added to shortlist",
        "flag": "Flagged for review",
    }[action]
    new_note = "" if action == "note" else no_update
    return dbc.Alert(label, color="success", duration=2500), new_note
