import os

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, callback, dcc, html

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


NAV_ITEMS = [
    {"label": "Trust Desk",       "icon": "fas fa-shield-alt",     "href": "/"},
    {"label": "Desert Planner",   "icon": "fas fa-map-marked-alt", "href": "/desert"},
    {"label": "Referral Copilot", "icon": "fas fa-microscope",     "href": "/referral"},
    {"label": "Data Readiness",   "icon": "fas fa-database",       "href": "/data-readiness"},
    {"label": "My Work",          "icon": "fas fa-clipboard-list", "href": "/my-work"},
    {"label": "How we built it",  "icon": "fas fa-flask",          "href": "/methodology"},
]


NAVBAR = dbc.Navbar(
    dbc.Container(
        [
            dbc.NavbarBrand(
                [
                    html.I(className="fas fa-hospital-alt me-2"),
                    "FacilityLens",
                    html.Small(
                        " for Virtue Foundation",
                        className="fw-normal text-light opacity-75 ms-1",
                    ),
                ],
                href="/",
                className="fw-bold",
            ),
            dbc.Nav(
                [
                    dbc.NavItem(
                        dbc.NavLink(
                            [html.I(className=f"{item['icon']} me-1"), item["label"]],
                            href=item["href"],
                            className="px-3",
                        )
                    )
                    for item in NAV_ITEMS
                ],
                navbar=True,
            ),
        ],
        fluid=True,
    ),
    color="dark",
    dark=True,
    className="mb-0",
)


TAGLINE = dbc.Container(
    dbc.Row(
        [
            dbc.Col(
                html.Div(
                    [
                        html.Small(
                            "Helping Virtue Foundation plan surgical missions across India — ",
                            className="text-muted",
                        ),
                        html.Small(
                            [
                                dbc.Badge("10,088 facilities", color="light", text_color="dark", className="me-1"),
                                dbc.Badge("706 districts",     color="light", text_color="dark", className="me-1"),
                                dbc.Badge("every claim cited", color="info", className="me-1"),
                            ]
                        ),
                    ]
                ),
                md=9,
            ),
            dbc.Col(
                dbc.NavLink(
                    [html.I(className="fas fa-flask me-1"), "How we built this →"],
                    href="/methodology",
                    className="text-end small",
                ),
                md=3,
                className="text-end",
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
        TAGLINE,
        html.Div(id="page-content", className="page-wrapper"),
    ]
)


from pages import (  # noqa: E402
    data_readiness,
    desert,
    facility_detail,
    map_view,
    methodology,
    my_work,
    referral,
    trust_board,
)


@callback(Output("page-content", "children"), Input("url", "pathname"))
def display_page(pathname):
    if pathname == "/desert":
        return desert.layout()
    if pathname == "/my-work":
        return my_work.layout()
    if pathname == "/methodology":
        return methodology.layout()
    if pathname and pathname.startswith("/facility/"):
        facility_pk = pathname.replace("/facility/", "")
        return facility_detail.layout(facility_pk)
    if pathname == "/referral":
        return referral.layout()
    if pathname == "/data-readiness":
        return data_readiness.layout()
    # Stub route (unlinked from nav, reachable by URL)
    if pathname == "/map":
        return map_view.layout()
    return trust_board.layout()


if __name__ == "__main__":
    from db import init_schema
    init_schema()
    port = int(os.environ.get("DATABRICKS_APP_PORT", 8000))
    app.run(host="0.0.0.0", port=port, debug=True)
