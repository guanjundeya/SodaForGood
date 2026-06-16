import os

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, ctx, dcc, html, no_update

app = dash.Dash(
    __name__,
    external_stylesheets=[
        dbc.themes.BOOTSTRAP,
        dbc.icons.FONT_AWESOME,
        "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap",
    ],
    suppress_callback_exceptions=True,
    title="FacilityLens — Healthcare Planning Intelligence",
    meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}],
)

server = app.server

# --- Workflow-oriented navigation ---

WORKFLOW_STEPS = [
    {"label": "Find Facilities", "icon": "fas fa-search", "href": "/", "step": 1},
    {"label": "Inspect Evidence", "icon": "fas fa-microscope", "href": "/referral", "step": 2},
    {"label": "View Deserts", "icon": "fas fa-map-marked-alt", "href": "/desert", "step": 3},
    {"label": "Check Data Quality", "icon": "fas fa-database", "href": "/data-readiness", "step": 4},
    {"label": "My Plan", "icon": "fas fa-clipboard-list", "href": "/my-work", "step": 5},
]

NAVBAR = dbc.Navbar(
    dbc.Container(
        [
            dbc.NavbarBrand(
                [
                    html.I(className="fas fa-hospital-alt me-2"),
                    "FacilityLens",
                    html.Small(" Planning Tool", className="fw-normal text-light opacity-75 ms-1"),
                ],
                href="/",
                className="fw-bold",
            ),
            dbc.Nav(
                [
                    dbc.NavItem(
                        dbc.NavLink(
                            [
                                html.I(className=f"{s['icon']} me-1"),
                                s["label"],
                            ],
                            href=s["href"],
                            id=f"nav-step-{s['step']}",
                            className="px-3",
                        )
                    )
                    for s in WORKFLOW_STEPS
                ],
                navbar=True,
            ),
            dbc.NavItem(
                dbc.NavLink(
                    [html.I(className="fas fa-map me-1"), "Map"],
                    href="/map",
                    id="nav-map",
                    className="px-2 text-light opacity-75",
                ),
            ),
        ],
        fluid=True,
    ),
    color="dark",
    dark=True,
    className="mb-0",
)

WORKFLOW_BANNER = dbc.Container(
    dbc.Row(
        [
            dbc.Col(
                html.Div(
                    [
                        html.Small("Planner workflow: ", className="fw-bold text-muted"),
                        html.Small(
                            "Find care need → Inspect evidence → Understand gaps → Save decisions",
                            className="text-muted",
                        ),
                    ]
                ),
                md=8,
            ),
            dbc.Col(
                html.Div(
                    [
                        dbc.Badge("10,088 facilities", color="light", text_color="dark", className="me-1"),
                        dbc.Badge("706 districts", color="light", text_color="dark", className="me-1"),
                        dbc.Badge("Evidence-cited", color="info", className="me-1"),
                    ],
                    className="text-end",
                ),
                md=4,
            ),
        ],
        className="align-items-center",
    ),
    fluid=True,
    className="workflow-banner",
)

app.layout = html.Div(
    [
        dcc.Location(id="url", refresh=False),
        NAVBAR,
        WORKFLOW_BANNER,
        html.Div(id="page-content", className="page-wrapper"),
    ]
)


from pages import (
    data_readiness,
    desert,
    facility_detail,
    map_view,
    my_work,
    referral,
    trust_board,
)


@callback(Output("page-content", "children"), Input("url", "pathname"))
def display_page(pathname):
    if pathname == "/map":
        return map_view.layout()
    elif pathname == "/desert":
        return desert.layout()
    elif pathname == "/referral":
        return referral.layout()
    elif pathname == "/data-readiness":
        return data_readiness.layout()
    elif pathname == "/my-work":
        return my_work.layout()
    elif pathname and pathname.startswith("/facility/"):
        facility_pk = pathname.replace("/facility/", "")
        return facility_detail.layout(facility_pk)
    return trust_board.layout()


if __name__ == "__main__":
    from db import init_schema
    init_schema()
    port = int(os.environ.get("DATABRICKS_APP_PORT", 8000))
    app.run(host="0.0.0.0", port=port, debug=True)
