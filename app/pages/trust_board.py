import math

import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output, State, no_update, ctx, ALL

from components.uncertainty_badge import make_badge
from db import query, write_review, current_user

PAGE_SIZE = 25


def _pagination_bar(page, max_pages):
    at_first = page <= 1
    at_last = page >= max_pages
    return [f"Page {page} of {max_pages}", at_first, at_last]

STATE_LIST_QUERY = """
SELECT DISTINCT address_stateOrRegion AS state
FROM facilities_enriched
WHERE address_stateOrRegion IS NOT NULL
ORDER BY state
"""


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-search me-2"), "Step 1: Find Facilities"],
                className="mb-1",
            ),
            html.P(
                "Search for facilities by care need, location, or name. "
                "Badges show how much evidence supports each facility's claims.",
                className="text-muted mb-2",
            ),
            dbc.Collapse(
                dbc.Card(
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col([
                                html.P([
                                    html.Strong("How to use: "),
                                    "Type a care need (e.g. \"cardiac\", \"dialysis\", \"maternal\") or facility name. "
                                    "Click ",
                                    html.I(className="fas fa-chevron-right text-primary"),
                                    " to inspect evidence. Use ",
                                    html.I(className="fas fa-star text-success"),
                                    " to shortlist or ",
                                    html.I(className="fas fa-flag text-danger"),
                                    " to flag for review.",
                                ], className="small mb-2"),
                                html.P([
                                    html.Strong("What do badges mean? "),
                                    "They measure ",
                                    html.Em("data confidence"),
                                    " (how much evidence we found), not clinical quality. "
                                    "A green badge means multiple sources confirmed the facility's claims.",
                                ], className="small mb-0"),
                            ], md=10),
                            dbc.Col(
                                dbc.Button(
                                    html.I(className="fas fa-times"),
                                    id="tb-dismiss-welcome",
                                    color="link",
                                    size="sm",
                                    className="text-muted",
                                ),
                                md=2,
                                className="text-end",
                            ),
                        ]),
                    ]),
                    className="mb-3 border-start border-primary border-3",
                ),
                id="tb-welcome-panel",
                is_open=True,
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.InputGroup(
                            [
                                dbc.InputGroupText(html.I(className="fas fa-search")),
                                dbc.Input(
                                    id="tb-search",
                                    placeholder="Search facility name or capability...",
                                    type="text",
                                    debounce=True,
                                ),
                                dbc.Button(
                                    html.I(className="fas fa-times"),
                                    id="tb-clear-search",
                                    color="outline-secondary",
                                    size="sm",
                                    title="Clear search",
                                ),
                            ]
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dcc.Dropdown(
                            id="tb-state-filter",
                            placeholder="All states",
                            clearable=True,
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        dbc.RadioItems(
                            id="tb-tier-filter",
                            options=[
                                {"label": "All", "value": "all"},
                                {"label": "High Confidence", "value": "high"},
                                {"label": "Medium", "value": "medium"},
                                {"label": "Low Confidence", "value": "low"},
                            ],
                            value="all",
                            inline=True,
                            className="mt-1",
                        ),
                        md=5,
                    ),
                ],
                className="mb-3",
            ),
            html.Div(id="tb-summary", className="text-muted small mb-2"),
            dcc.Store(id="tb-page", data=1),
            dcc.Loading(
                html.Div(id="tb-results"),
                type="circle",
                color="#2B6CB0",
            ),
            dbc.Row(
                dbc.Col(
                    dbc.ButtonGroup(
                        [
                            dbc.Button(
                                [html.I(className="fas fa-chevron-left me-1"), "Prev"],
                                id="tb-prev",
                                color="outline-secondary",
                                size="sm",
                                disabled=True,
                            ),
                            dbc.Button(
                                "Page 1",
                                id="tb-page-label",
                                color="light",
                                size="sm",
                                disabled=True,
                                style={"pointerEvents": "none", "minWidth": "110px"},
                            ),
                            dbc.Button(
                                ["Next", html.I(className="fas fa-chevron-right ms-1")],
                                id="tb-next",
                                color="outline-secondary",
                                size="sm",
                                disabled=True,
                            ),
                        ],
                    ),
                    className="d-flex justify-content-center my-3",
                ),
            ),
            dbc.Toast(
                id="tb-action-toast",
                header="Action",
                is_open=False,
                duration=2500,
                style={"position": "fixed", "top": 10, "right": 10, "width": 280, "zIndex": 9999},
                icon="success",
            ),
        ],
        fluid=True,
    )


def _facility_row(f):
    score = f.get("overall_score")
    n_sources = f.get("n_sources", 0)
    geo = f.get("geo_confidence", "unknown")
    n_fields = f.get("n_fields_populated_key", 0)
    uid = f.get("facility_pk", "")

    return dbc.ListGroupItem(
        dbc.Row(
            [
                dbc.Col(
                    [
                        html.Div(
                            [
                                html.Strong(f.get("name", "Unknown")),
                                make_badge(score, n_sources, geo, n_fields),
                            ],
                            className="d-flex align-items-center gap-2",
                        ),
                        html.Small(
                            f"{f.get('city', '')} | {f.get('state', '')}",
                            className="text-muted",
                        ),
                    ],
                    md=5,
                ),
                dbc.Col(
                    html.Small(
                        f.get("evidence_summary", ""),
                        className="text-muted",
                    ),
                    md=4,
                ),
                dbc.Col(
                    dbc.ButtonGroup(
                        [
                            dbc.Button(
                                html.I(className="fas fa-star"),
                                id={"type": "tb-shortlist", "id": uid},
                                color="outline-success",
                                size="sm",
                                title="Add to Shortlist",
                            ),
                            dbc.Button(
                                html.I(className="fas fa-flag"),
                                id={"type": "tb-flag", "id": uid},
                                color="outline-danger",
                                size="sm",
                                title="Flag for Review",
                            ),
                            dbc.Button(
                                html.I(className="fas fa-chevron-right"),
                                href=f"/facility/{uid}",
                                color="link",
                                size="sm",
                                title="View Detail",
                            ),
                        ],
                        size="sm",
                    ),
                    md=3,
                    className="text-end",
                ),
            ],
            align="center",
        ),
        action=True,
    )


def _build_query(search, state, tier, page):
    where = ["1=1"]
    params = []
    if search:
        where.append(
            "(LOWER(f.name) LIKE %s OR LOWER(ARRAY_JOIN(f.capability_clean, ' ')) LIKE %s)"
        )
        like = f"%{search.lower()}%"
        params.extend([like, like])
    if state:
        where.append("f.address_stateOrRegion = %s")
        params.append(state)
    if tier == "high":
        where.append("t.band = 'Green' AND f.geo_confidence = 'matched'")
    elif tier == "medium":
        where.append("t.band = 'Amber'")
    elif tier == "low":
        where.append("(t.band = 'Red' OR t.overall_score IS NULL OR f.geo_confidence = 'unmatched')")

    base = f"""
        FROM facilities_enriched f
        LEFT JOIN trust_scores t ON f.facility_pk = t.facility_pk
        WHERE {' AND '.join(where)}
    """
    count_sql = f"SELECT COUNT(*) AS n {base}"
    list_sql = f"""
        SELECT
            f.facility_pk, f.name, f.address_stateOrRegion AS state,
            f.address_city AS city,
            ARRAY_JOIN(f.capability_clean, ', ') AS capability,
            f.geo_confidence,
            t.overall_score, t.band, t.n_sources, t.n_fields_populated_key,
            t.evidence_summary
        {base}
        ORDER BY t.overall_score DESC NULLS LAST
        LIMIT %s OFFSET %s
    """
    list_params = params + [PAGE_SIZE, (page - 1) * PAGE_SIZE]
    return count_sql, params, list_sql, list_params


@callback(
    Output("tb-state-filter", "options"),
    Input("url", "pathname"),
)
def _populate_states(_pathname):
    try:
        rows = query(STATE_LIST_QUERY)
    except Exception:
        return []
    return [{"label": r["state"], "value": r["state"]} for r in rows if r.get("state")]


@callback(
    Output("tb-search", "value"),
    Input("tb-clear-search", "n_clicks"),
    prevent_initial_call=True,
)
def _clear_search(_n):
    return ""


@callback(
    Output("tb-welcome-panel", "is_open"),
    Input("tb-dismiss-welcome", "n_clicks"),
    prevent_initial_call=True,
)
def _dismiss_welcome(_n):
    return False


@callback(
    Output("tb-page", "data"),
    Input("tb-prev", "n_clicks"),
    Input("tb-next", "n_clicks"),
    Input("tb-search", "value"),
    Input("tb-state-filter", "value"),
    Input("tb-tier-filter", "value"),
    State("tb-page", "data"),
    prevent_initial_call=True,
)
def _update_page(prev_clicks, next_clicks, search, state, tier, current_page):
    triggered = ctx.triggered_id
    if triggered in ("tb-search", "tb-state-filter", "tb-tier-filter"):
        return 1
    page = current_page or 1
    if triggered == "tb-prev":
        return max(1, page - 1)
    if triggered == "tb-next":
        return page + 1
    return page


@callback(
    Output("tb-results", "children"),
    Output("tb-summary", "children"),
    Output("tb-prev", "disabled"),
    Output("tb-next", "disabled"),
    Output("tb-page-label", "children"),
    Input("tb-search", "value"),
    Input("tb-state-filter", "value"),
    Input("tb-tier-filter", "value"),
    Input("tb-page", "data"),
)
def _render_facility_list(search, state, tier, page):
    page = page or 1
    count_sql, count_params, list_sql, list_params = _build_query(search, state, tier, page)
    try:
        total = int(float(query(count_sql, count_params)[0]["n"]))
        rows = query(list_sql, list_params)
    except Exception as exc:
        print(f"[trust_board] Error: {exc}")
        return dbc.Alert([html.I(className="fas fa-exclamation-circle me-2"), "Unable to load facilities. Please try again."], color="warning"), "", True, True, "—"

    max_pages = max(1, math.ceil(total / PAGE_SIZE))

    if not rows:
        return (
            dbc.Alert("No facilities match your filters.", color="light"),
            f"0 of {total:,} facilities",
            True, True, "—",
        )

    start = (page - 1) * PAGE_SIZE + 1
    end = min(page * PAGE_SIZE, total)
    summary = f"Showing {start:,}–{end:,} of {total:,} facilities"
    label = f"Page {page} of {max_pages}"
    return (
        dbc.ListGroup([_facility_row(r) for r in rows]),
        summary,
        page <= 1,
        page >= max_pages,
        label,
    )


@callback(
    Output("tb-action-toast", "is_open"),
    Output("tb-action-toast", "children"),
    Input({"type": "tb-shortlist", "id": ALL}, "n_clicks"),
    Input({"type": "tb-flag", "id": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def _quick_action(shortlist_clicks, flag_clicks):
    all_clicks = (shortlist_clicks or []) + (flag_clicks or [])
    if not any(c for c in all_clicks if c):
        return False, ""

    triggered = ctx.triggered_id
    if not triggered:
        return False, ""
    facility_id = triggered.get("id", "")
    action_type = triggered.get("type", "")

    if not facility_id:
        return False, ""

    action = "shortlist" if "shortlist" in action_type else "flag"
    try:
        write_review(facility_id, current_user(), action, None)
    except Exception as exc:
        return True, f"Save failed: {exc}"

    label = "Added to shortlist" if action == "shortlist" else "Flagged for review"
    return True, label
