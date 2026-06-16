"""Trust Board (T1) — `/`

Per `docs/track1-plan.md §2.1`: a navigation surface, not a destination.
Scrollable, sortable list of facilities ranked by trust score.

Controls: name search (case-insensitive LIKE), optional state dropdown,
pagination at 25 rows. **No facets** (no tier filter, no operator filter).
The detail page (`/facility/<id>`) is where the real work happens.
"""
import math

import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, ctx, dcc, html

from db import query


_BAND_COLOR = {"Green": "success", "Amber": "warning", "Red": "danger"}
_BAND_LABEL = {"Green": "High Trust", "Amber": "Medium Trust", "Red": "Low Trust"}


def _band_badge(band, score):
    """Trust-band badge for the board: drives off the canonical band only.
    The uncertainty badge (which mixes geo_confidence) lives on the detail page."""
    try:
        score_int = int(round(float(score))) if score is not None else None
    except (TypeError, ValueError):
        score_int = None
    if not band:
        return dbc.Badge("No score", className="badge-soft-secondary")
    label = _BAND_LABEL.get(band, band)
    suffix = f" · {score_int}" if score_int is not None else ""
    return dbc.Badge(
        f"{label}{suffix}",
        pill=True,
        className=f"badge-soft-{_BAND_COLOR.get(band, 'secondary')}",
    )

PAGE_SIZE = 25

STATE_LIST_QUERY = """
SELECT DISTINCT address_stateOrRegion AS state
FROM facilities_enriched
WHERE address_stateOrRegion IS NOT NULL
  AND TRIM(address_stateOrRegion) != ''
ORDER BY state
"""


# --- Page header explainers --------------------------------------------------

HOWTO_STRIP = html.Div(
    [
        html.Div("What you can do here", className="howto-title"),
        html.Ol(
            [
                html.Li("Search by name, city, or capability (e.g. cardiac, dialysis)."),
                html.Li("Open a facility to see the trust score broken down — every claim cited."),
                html.Li("Save a note, shortlist it, or refer a patient elsewhere."),
            ]
        ),
    ],
    className="howto-strip",
)

WHY_THIS_SCORE = dbc.Card(
    dbc.CardBody(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Strong("How we score every facility ", className="me-1"),
                            html.Span(
                                "We blend five signals: how many independent websites mention "
                                "the facility (40%), how complete its profile is (25%), how "
                                "specific its claims are (20%), how recently it was active "
                                "online (10%), and whether a government / hospital site lists "
                                "it (5%). Records that contradict themselves (e.g. 1,200 beds "
                                "with 1 doctor) lose 20 points.",
                                className="text-muted small",
                            ),
                        ],
                        md=10,
                    ),
                    dbc.Col(
                        dbc.NavLink(
                            ["See full methodology ", html.I(className="fas fa-arrow-right ms-1")],
                            href="/methodology",
                            className="small text-end",
                        ),
                        md=2,
                        className="text-end",
                    ),
                ]
            )
        ]
    ),
    className="mb-3 border-start border-primary border-3 shadow-sm",
)


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-shield-alt me-2"), "Facility Trust Desk"],
                className="mb-1",
            ),
            html.P(
                "10,088 Indian healthcare facilities, ranked by how well their claims "
                "are corroborated. Click any row to inspect the underlying evidence.",
                className="text-muted mb-2",
            ),
            HOWTO_STRIP,
            WHY_THIS_SCORE,
            dbc.Row(
                [
                    dbc.Col(
                        dbc.InputGroup(
                            [
                                dbc.InputGroupText(html.I(className="fas fa-search")),
                                dbc.Input(
                                    id="tb-search",
                                    placeholder="Search by name or capability (e.g. cardiac, dialysis)…",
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
                        md=5,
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
                        dcc.Dropdown(
                            id="tb-band-filter",
                            options=[
                                {"label": "All trust levels", "value": "all"},
                                {"label": "High Trust (Green)", "value": "Green"},
                                {"label": "Medium Trust (Amber)", "value": "Amber"},
                                {"label": "Low Trust (Red)", "value": "Red"},
                            ],
                            value="all",
                            clearable=False,
                        ),
                        md=2,
                    ),
                    dbc.Col(
                        dcc.Dropdown(
                            id="tb-sort",
                            options=[
                                {"label": "Most trusted first", "value": "score_desc"},
                                {"label": "Least trusted first", "value": "score_asc"},
                                {"label": "Name (A → Z)", "value": "name"},
                            ],
                            value="score_desc",
                            clearable=False,
                        ),
                        md=2,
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
        ],
        fluid=True,
    )


# --- Row rendering ------------------------------------------------------------

_TYPE_LABEL = {
    "hospital": "Hospital",
    "clinic":   "Clinic",
    "dentist":  "Dentist",
}


def _type_chip(facility_type):
    if not facility_type or facility_type == "null":
        return None
    label = _TYPE_LABEL.get(str(facility_type).lower(), str(facility_type).title())
    return dbc.Badge(label, color="light", text_color="dark", className="ms-2 fw-normal")


def _facility_row(f):
    score = f.get("overall_score")
    band = f.get("band")
    n_sources = f.get("n_sources", 0) or 0
    n_domains = f.get("n_distinct_domains", 0) or 0
    uid = f.get("facility_pk", "")

    return dbc.ListGroupItem(
        dbc.Row(
            [
                dbc.Col(
                    [
                        html.Div(
                            [
                                html.Strong(f.get("name") or "Unknown"),
                                _type_chip(f.get("facility_type")),
                            ],
                            className="d-flex align-items-center flex-wrap",
                        ),
                        html.Small(
                            f"{f.get('city', '') or ''}{', ' if f.get('city') and f.get('state') else ''}{f.get('state', '') or ''}",
                            className="text-muted",
                        ),
                    ],
                    md=5,
                ),
                dbc.Col(
                    _band_badge(band, score),
                    md=2,
                    className="d-flex align-items-center",
                ),
                dbc.Col(
                    html.Small(
                        f"{int(n_sources)} sources · {int(n_domains)} domains",
                        className="text-muted",
                    ),
                    md=3,
                    className="d-flex align-items-center",
                ),
                dbc.Col(
                    dbc.Button(
                        ["Inspect ", html.I(className="fas fa-chevron-right ms-1")],
                        href=f"/facility/{uid}",
                        color="link",
                        size="sm",
                    ),
                    md=2,
                    className="text-end",
                ),
            ],
            align="center",
        ),
        action=True,
    )


# --- Query construction ------------------------------------------------------

def _build_query(search, state, band, sort, page):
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
    if band and band in ("Green", "Amber", "Red"):
        where.append("t.band = %s")
        params.append(band)

    base = f"""
        FROM facilities_enriched f
        LEFT JOIN trust_scores t ON f.facility_pk = t.facility_pk
        WHERE {' AND '.join(where)}
    """

    # Tie-breakers matter — many facilities cluster at score=100 (36 of them).
    # Within a tied score, prefer the most-corroborated record (more distinct
    # domains → harder-to-game signal), then sources, then alphabetical.
    if sort == "name":
        order = "f.name ASC"
    elif sort == "score_asc":
        # NULLS FIRST is intentional — facilities with no trust score yet are
        # the lowest-trust observation we have. Then break ties the same way
        # as score_desc, which on ascending becomes least-corroborated first.
        order = (
            "t.overall_score ASC NULLS FIRST, "
            "t.n_distinct_domains ASC NULLS FIRST, "
            "t.n_sources ASC NULLS FIRST, "
            "f.name ASC"
        )
    else:
        order = (
            "t.overall_score DESC NULLS LAST, "
            "t.n_distinct_domains DESC NULLS LAST, "
            "t.n_sources DESC NULLS LAST, "
            "f.name ASC"
        )

    count_sql = f"SELECT COUNT(*) AS n {base}"
    list_sql = f"""
        SELECT
            f.facility_pk,
            f.name,
            f.facilityTypeId AS facility_type,
            f.address_stateOrRegion AS state,
            f.address_city AS city,
            f.geo_confidence,
            t.overall_score,
            t.band,
            t.n_sources,
            t.n_distinct_domains,
            t.n_fields_populated_key
        {base}
        ORDER BY {order}
        LIMIT %s OFFSET %s
    """
    list_params = params + [PAGE_SIZE, (page - 1) * PAGE_SIZE]
    return count_sql, params, list_sql, list_params


# --- Callbacks ---------------------------------------------------------------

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
    Output("tb-page", "data"),
    Input("tb-prev", "n_clicks"),
    Input("tb-next", "n_clicks"),
    Input("tb-search", "value"),
    Input("tb-state-filter", "value"),
    Input("tb-band-filter", "value"),
    Input("tb-sort", "value"),
    State("tb-page", "data"),
    prevent_initial_call=True,
)
def _update_page(_prev, _next, _search, _state, _band, _sort, current_page):
    triggered = ctx.triggered_id
    if triggered in ("tb-search", "tb-state-filter", "tb-band-filter", "tb-sort"):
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
    Input("tb-band-filter", "value"),
    Input("tb-sort", "value"),
    Input("tb-page", "data"),
)
def _render_facility_list(search, state, band, sort, page):
    page = page or 1
    band_arg = band if band in ("Green", "Amber", "Red") else None
    count_sql, count_params, list_sql, list_params = _build_query(
        search, state, band_arg, sort, page
    )
    try:
        total = int(float(query(count_sql, count_params)[0]["n"]))
        rows = query(list_sql, list_params)
    except Exception as exc:
        print(f"[trust_board] Error: {exc}")
        return (
            dbc.Alert(
                [html.I(className="fas fa-exclamation-circle me-2"),
                 "Unable to load facilities. Please try again."],
                color="warning",
            ),
            "",
            True, True, "—",
        )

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
