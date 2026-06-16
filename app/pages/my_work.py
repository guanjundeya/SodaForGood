import io
import csv

import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output, State, ALL, ctx, no_update

from db import query, current_user, delete_review

MY_WORK_QUERY = """
SELECT r.review_id, r.facility_id, r.action, r.value, r.created_at,
       f.name AS facility_name
FROM user_reviews r
LEFT JOIN facilities_enriched f ON r.facility_id = f.facility_pk
WHERE r.user_id = %s
ORDER BY r.created_at DESC
"""

TAB_TO_ACTIONS = {
    "tab-all": None,
    "tab-notes": ("note",),
    "tab-shortlist": ("shortlist",),
    "tab-flagged": ("flag",),
}


def layout():
    intro = html.Div(
        [
            html.Div("Your private planning workspace", className="intro-title"),
            html.Div(
                [
                    "Every action you take across the app — notes, shortlists, flags, "
                    "referrals — persists to ",
                    html.Code("workspace.facilitylens_gold.user_reviews"),
                    " keyed by user. Notes and shortlists are private; flags route to "
                    "the Data Readiness Desk for steward triage.",
                ],
                className="intro-rationale",
            ),
            html.Ol(
                [
                    html.Li("Filter by tab — All, Notes, Shortlist, or Flagged."),
                    html.Li("Click any facility name to jump back to its detail page."),
                    html.Li("Export the lot as CSV when you're ready to share."),
                ]
            ),
        ],
        className="intro-card",
    )
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-clipboard-list me-2"), "My Work"],
                className="mb-1",
            ),
            intro,
            dbc.Tabs(
                [
                    dbc.Tab(label="All actions", tab_id="tab-all"),
                    dbc.Tab(label="Notes", tab_id="tab-notes"),
                    dbc.Tab(label="Shortlist", tab_id="tab-shortlist"),
                    dbc.Tab(label="Flagged", tab_id="tab-flagged"),
                ],
                id="mw-tabs",
                active_tab="tab-all",
                className="mb-3",
            ),
            dcc.Loading(
                html.Div(id="mw-content"),
                type="circle",
                color="#2B6CB0",
            ),
            dcc.Download(id="mw-download"),
            html.Hr(),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Button(
                            [html.I(className="fas fa-download me-1"), "Export as CSV"],
                            id="mw-export",
                            color="outline-secondary",
                            size="sm",
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        html.Small(
                            "Your work persists across sessions and is private to you.",
                            className="text-muted",
                        ),
                        md=9,
                    ),
                ]
            ),
        ],
        fluid=True,
    )


def _action_icon(action):
    icons = {
        "note": "fas fa-sticky-note text-primary",
        "shortlist": "fas fa-star text-success",
        "flag": "fas fa-flag text-danger",
        "override": "fas fa-edit text-warning",
    }
    return icons.get(action, "fas fa-circle")


def _action_row(item):
    return dbc.ListGroupItem(
        dbc.Row(
            [
                dbc.Col(
                    html.I(className=_action_icon(item.get("action"))),
                    md=1,
                ),
                dbc.Col(
                    [
                        dcc.Link(
                            html.Strong(item.get("facility_name") or "Unknown"),
                            href=f"/facility/{item.get('facility_id', '')}",
                        ),
                        html.Br(),
                        html.Small(item.get("value") or "", className="text-muted"),
                    ],
                    md=7,
                ),
                dbc.Col(
                    html.Small(
                        str(item.get("created_at", ""))[:16],
                        className="text-muted",
                    ),
                    md=2,
                ),
                dbc.Col(
                    dbc.Button(
                        html.I(className="fas fa-trash"),
                        color="link",
                        size="sm",
                        className="text-danger",
                        id={"type": "mw-delete", "id": item.get("review_id", "")},
                    ),
                    md=2,
                    className="text-end",
                ),
            ],
            align="center",
        )
    )


def _load_rows():
    user_id = current_user()
    try:
        return query(MY_WORK_QUERY, [user_id])
    except Exception:
        return []


@callback(
    Output("mw-content", "children"),
    Input("mw-tabs", "active_tab"),
)
def _render_my_work(active):
    rows = _load_rows()
    actions = TAB_TO_ACTIONS.get(active)
    if actions:
        rows = [r for r in rows if r.get("action") in actions]
    if not rows:
        return dbc.Card(dbc.CardBody([
            html.Div(html.I(className="fas fa-clipboard-list fa-3x text-muted"), className="text-center mb-3"),
            html.H5("Your plan is empty", className="text-center"),
            html.P(
                "Start by finding facilities on the Trust Desk, inspecting evidence on a "
                "detail page, then using the shortlist / flag / note buttons to build a plan.",
                className="text-muted text-center mb-3",
            ),
            html.Div([
                dbc.Button(
                    [html.I(className="fas fa-shield-alt me-1"), "Trust Desk"],
                    href="/", color="primary", size="sm", className="me-2",
                ),
                dbc.Button(
                    [html.I(className="fas fa-map-marked-alt me-1"), "Desert Planner"],
                    href="/desert", color="outline-primary", size="sm",
                ),
            ], className="text-center"),
        ]), className="py-4")
    return dbc.ListGroup([_action_row(r) for r in rows])


@callback(
    Output("mw-content", "children", allow_duplicate=True),
    Input({"type": "mw-delete", "id": ALL}, "n_clicks"),
    State("mw-tabs", "active_tab"),
    prevent_initial_call=True,
)
def _delete_action(_clicks, active):
    triggered = ctx.triggered_id
    if not triggered or not isinstance(triggered, dict):
        return no_update
    if not any(_clicks):
        return no_update
    review_id = triggered.get("id")
    if not review_id:
        return no_update
    try:
        delete_review(review_id, current_user())
    except Exception as exc:
        return dbc.Alert(f"Delete failed: {exc}", color="danger")
    return _render_my_work(active)


@callback(
    Output("mw-download", "data"),
    Input("mw-export", "n_clicks"),
    prevent_initial_call=True,
)
def _export_csv(_n_clicks):
    rows = _load_rows()
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["created_at", "action", "facility_id", "facility_name", "value"],
    )
    writer.writeheader()
    for r in rows:
        writer.writerow({k: r.get(k, "") for k in writer.fieldnames})
    return {"content": buf.getvalue(), "filename": "facilitylens_my_work.csv"}
