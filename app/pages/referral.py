import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output, State, no_update

from components.uncertainty_badge import make_badge
from db import query, query_df
from agents import referral_query

STATE_LIST_QUERY = """
SELECT DISTINCT address_state AS state
FROM facilities_enriched
WHERE address_state IS NOT NULL AND address_state != 'null'
ORDER BY state
"""

ENRICH_BY_IDS = """
SELECT
    f.unique_id, f.name, f.address_city, f.address_state,
    f.capability, f.geo_confidence,
    t.overall_score, t.n_sources
FROM facilities_enriched f
LEFT JOIN trust_scores t ON f.unique_id = t.facility_id
WHERE f.unique_id IN ({placeholders})
"""


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-microscope me-2"), "Step 2: Find Care for a Need"],
                className="mb-1",
            ),
            html.P(
                "Describe a care need in plain language. The system finds facilities that claim to offer it, "
                "ranked by data confidence and relevance.",
                className="text-muted mb-2",
            ),
            html.P([
                html.I(className="fas fa-info-circle text-info me-1"),
                html.Small(
                    "Results show facilities that CLAIM this capability. "
                    "Always inspect the raw evidence before making a planning decision.",
                    className="text-muted",
                ),
            ], className="mb-3"),
            dbc.Card(
                dbc.CardBody(
                    [
                        dbc.Row(
                            [
                                dbc.Col(
                                    dbc.InputGroup(
                                        [
                                            dbc.InputGroupText(
                                                html.I(className="fas fa-search")
                                            ),
                                            dbc.Input(
                                                id="referral-query",
                                                placeholder="e.g. cardiac surgery, maternal care, dialysis...",
                                                type="text",
                                                debounce=True,
                                            ),
                                        ]
                                    ),
                                    md=6,
                                ),
                                dbc.Col(
                                    dcc.Dropdown(
                                        id="referral-state",
                                        placeholder="State (optional)",
                                        clearable=True,
                                    ),
                                    md=3,
                                ),
                                dbc.Col(
                                    dbc.Button(
                                        [html.I(className="fas fa-paper-plane me-1"), "Find"],
                                        id="referral-submit",
                                        color="primary",
                                        className="w-100",
                                    ),
                                    md=3,
                                ),
                            ]
                        ),
                    ]
                ),
                className="mb-3",
            ),
            html.Div(id="referral-ranking-note", className="mb-3"),
            dcc.Loading(html.Div(id="referral-results"), type="circle", color="#2B6CB0"),
            html.Div(
                dbc.InputGroup(
                    [
                        dbc.Input(
                            id="referral-followup",
                            placeholder="Follow up (e.g. 'try Maharashtra' or 'what about dialysis?')...",
                            type="text",
                            debounce=True,
                        ),
                        dbc.Button("Send", id="referral-followup-btn", color="secondary"),
                    ],
                    className="mt-3",
                ),
                id="referral-followup-area",
                style={"display": "none"},
            ),
        ],
        fluid=True,
    )


def _result_card(rank, facility):
    name = facility.get("name", "Unknown")
    score = facility.get("overall_score")
    n_sources = facility.get("n_sources", 0)
    geo = facility.get("geo_confidence", "unknown")
    capability = facility.get("capability", "")
    state = facility.get("address_state", "")
    city = facility.get("address_city", "")
    match_reason = facility.get("match_reason", "Semantic match on capability text")

    return dbc.Card(
        [
            dbc.CardHeader(
                dbc.Row(
                    [
                        dbc.Col(
                            html.Span(
                                [
                                    dbc.Badge(f"#{rank}", color="primary", className="me-2"),
                                    html.Strong(name),
                                    make_badge(score, n_sources, geo),
                                ],
                                className="d-flex align-items-center gap-1",
                            ),
                            md=9,
                        ),
                        dbc.Col(
                            html.Small(f"{city}, {state}", className="text-muted"),
                            md=3,
                            className="text-end",
                        ),
                    ]
                )
            ),
            dbc.CardBody(
                [
                    html.P(
                        [html.Strong("Match rationale: "), match_reason],
                        className="small mb-2",
                    ),
                    html.P(
                        [html.Strong("Capability (raw): "), html.Code(capability[:300])],
                        className="small mb-0 text-muted",
                    ),
                ]
            ),
            dbc.CardFooter(
                dbc.Button(
                    "View Full Detail",
                    href=f"/facility/{facility.get('unique_id', '')}",
                    color="link",
                    size="sm",
                )
            ),
        ],
        className="mb-2 shadow-sm",
    )


@callback(
    Output("referral-state", "options"),
    Input("url", "pathname"),
)
def _populate_referral_states(pathname):
    if pathname != "/referral":
        return no_update
    try:
        rows = query(STATE_LIST_QUERY)
    except Exception:
        return []
    return [{"label": r["state"], "value": r["state"]} for r in rows if r.get("state")]


def _normalize_results(payload):
    """MAS may return a results list directly, or a fallback VS array. Normalize to list[dict]."""
    if isinstance(payload, dict) and "results" in payload:
        results = payload["results"]
    else:
        results = payload or []

    out = []
    for item in results:
        if isinstance(item, dict):
            out.append(item)
        elif isinstance(item, list):
            # Vector Search REST returns rows as positional arrays — pad to dict.
            keys = ["unique_id", "name", "capability", "address_state"]
            out.append(dict(zip(keys, item)))
    return out


@callback(
    Output("referral-results", "children"),
    Output("referral-followup-area", "style"),
    Output("referral-ranking-note", "children"),
    Input("referral-submit", "n_clicks"),
    Input("referral-followup-btn", "n_clicks"),
    State("referral-query", "value"),
    State("referral-state", "value"),
    State("referral-followup", "value"),
    prevent_initial_call=True,
)
def _run_referral(_n_clicks, _n_followup, query_text, state, followup):
    from dash import ctx
    triggered = ctx.triggered_id
    hide = {"display": "none"}
    show = {"display": "block"}

    if triggered == "referral-followup-btn" and followup:
        query_text = followup

    if not query_text:
        return dbc.Alert("Enter a need description (e.g. 'maternal care').", color="warning"), hide, ""

    try:
        payload = referral_query(query_text, state)
    except Exception as exc:
        print(f"[referral] Error: {exc}")
        return dbc.Alert([html.I(className="fas fa-exclamation-circle me-2"), "Unable to search facilities. Please try again."], color="warning"), hide, ""

    results = _normalize_results(payload)
    narrative = payload.get("narrative", "") if isinstance(payload, dict) else ""
    source = payload.get("source") if isinstance(payload, dict) else None

    if source == "vector_search_fallback":
        ranking_note = dbc.Alert(
            [html.I(className="fas fa-info-circle me-2"),
             "Ranked by semantic similarity. Trust badges sourced from Databricks SQL."],
            color="warning", className="mb-0",
        )
    else:
        ranking_note = dbc.Alert(
            [html.I(className="fas fa-info-circle me-2"),
             "Ranked by: trust score (60%) + semantic match (40%). All recommendations include uncertainty badges."],
            color="info", className="mb-0",
        )

    if not results and not narrative:
        return dbc.Alert("No matching facilities found.", color="light"), show, ranking_note

    if not results and narrative:
        return dbc.Card(
            dbc.CardBody([
                html.H5("AI Response", className="mb-2"),
                html.P(narrative, className="mb-0"),
            ]),
            className="shadow-sm",
        ), show, ranking_note

    # Hydrate with trust + geo if MAS returned only IDs.
    ids = [r.get("unique_id") for r in results if r.get("unique_id")]
    enriched_by_id = {}
    if ids:
        try:
            placeholders = ", ".join(f"'{uid}'" for uid in ids)
            enrich_sql = ENRICH_BY_IDS.format(placeholders=placeholders)
            for row in query(enrich_sql):
                enriched_by_id[row["unique_id"]] = row
        except Exception:
            pass

    cards = []
    if narrative:
        cards.append(dbc.Card(
            dbc.CardBody([
                html.H5("AI Summary", className="mb-2"),
                html.P(narrative, className="mb-0 small"),
            ]),
            className="shadow-sm mb-3",
        ))

    for idx, r in enumerate(results[:5], start=1):
        merged = {**enriched_by_id.get(r.get("unique_id"), {}), **r}
        cards.append(_result_card(idx, merged))
    return cards, show, ranking_note
