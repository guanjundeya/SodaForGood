import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output

from components.genie_widget import render as genie_embed
from db import query_df

DQ_QUERY = """
SELECT column_name, total_rows, sql_null_count, string_null_count,
       true_missing_count, true_missing_pct, consistency_issues, recommendation
FROM data_quality_report
ORDER BY true_missing_pct DESC
"""


def _completeness_color(pct):
    if pct is None:
        return "secondary"
    try:
        pct = float(pct)
    except (TypeError, ValueError):
        return "secondary"
    filled = 100 - pct
    if filled >= 80:
        return "success"
    if filled >= 50:
        return "warning"
    return "danger"


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-database me-2"), "Step 4: Can You Trust This Data?"],
                className="mb-1",
            ),
            html.P(
                "Before making planning decisions, understand what's missing or unreliable. "
                "This audit shows exactly where the data has gaps.",
                className="text-muted mb-3",
            ),
            dbc.Tabs(
                [
                    dbc.Tab(label="Quality Report", tab_id="tab-quality"),
                    dbc.Tab(label="Explore with Genie", tab_id="tab-genie"),
                ],
                id="dr-tabs",
                active_tab="tab-quality",
                className="mb-3",
            ),
            dcc.Loading(
                html.Div(id="dr-content"),
                type="circle",
                color="#2B6CB0",
            ),
        ],
        fluid=True,
    )


def quality_report_layout():
    return html.Div(
        [
            dbc.Alert(
                [
                    html.I(className="fas fa-exclamation-triangle me-2"),
                    html.Strong("Key finding: "),
                    "Missing values are stored as the string 'null', not SQL NULL. "
                    "True missing rates are 5-75x higher than naive NULL checks suggest.",
                ],
                color="danger",
                className="mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H2("64%", className="text-danger"),
                                    html.Small("numberDoctors truly missing"),
                                ]
                            )
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H2("75%", className="text-danger"),
                                    html.Small("capacity truly missing"),
                                ]
                            )
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H2("52%", className="text-warning"),
                                    html.Small("yearEstablished truly missing"),
                                ]
                            )
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H2("5.2%", className="text-warning"),
                                    html.Small("facilities with unmatched pincode"),
                                ]
                            )
                        ),
                        md=3,
                    ),
                ],
                className="mb-3",
            ),
            html.H5("Column Quality Matrix"),
            dcc.Loading(
                html.Div(id="dq-table"),
                type="circle",
                color="#2B6CB0",
            ),
            html.Hr(),
            html.H5("Consistency Issues", className="mt-3"),
            dbc.Alert(
                [
                    html.Strong("Cross-field anomaly: "),
                    "Several hospitals with capacity > 200 beds report only 1-3 doctors. "
                    "Examples: Medanta (1,391 beds, 1 doctor), Aravind Eye Hospital (650 beds, 1 doctor). "
                    "Likely a data extraction artifact — numberDoctors=1 may be a default value.",
                ],
                color="warning",
            ),
            html.H5("Recommendations", className="mt-3"),
            dbc.ListGroup(
                [
                    dbc.ListGroupItem(
                        [
                            dbc.Badge("Critical", color="danger", className="me-2"),
                            "Always filter: WHERE col != 'null' AND TRIM(col) != '' AND col IS NOT NULL",
                        ]
                    ),
                    dbc.ListGroupItem(
                        [
                            dbc.Badge("Critical", color="danger", className="me-2"),
                            "Never infer null as zero (capacity=null ≠ capacity=0)",
                        ]
                    ),
                    dbc.ListGroupItem(
                        [
                            dbc.Badge("High", color="warning", className="me-2"),
                            "Cross-validate numberDoctors against capacity — flag ratio < 1:100",
                        ]
                    ),
                    dbc.ListGroupItem(
                        [
                            dbc.Badge("Medium", color="info", className="me-2"),
                            "Deduplicate pincode→district before joining (7.7% ambiguity)",
                        ]
                    ),
                    dbc.ListGroupItem(
                        [
                            dbc.Badge("Medium", color="info", className="me-2"),
                            "NFHS-5 STRING columns contain '*' (suppressed) — use only DOUBLE columns",
                        ]
                    ),
                ],
                className="mb-3",
            ),
        ]
    )


def genie_layout():
    return html.Div(
        [
            dbc.Alert(
                [
                    html.I(className="fas fa-magic me-2"),
                    "Ask questions in natural language. Examples: ",
                    html.Em("'Which districts have the most red-badge facilities?' "),
                    html.Em("'Show facilities with cardiac procedures in Maharashtra'"),
                ],
                color="light",
                className="mb-3",
            ),
            genie_embed(),
        ]
    )


@callback(
    Output("dr-content", "children"),
    Input("dr-tabs", "active_tab"),
)
def _switch_dr_tab(active):
    if active == "tab-genie":
        return genie_layout()
    return quality_report_layout()


@callback(
    Output("dq-table", "children"),
    Input("dr-tabs", "active_tab"),
)
def _render_dq_table(active):
    if active != "tab-quality":
        return ""
    try:
        df = query_df(DQ_QUERY)
    except Exception as exc:
        print(f"[data_readiness] Error: {exc}")
        return dbc.Alert([html.I(className="fas fa-exclamation-circle me-2"), "Unable to load quality data. Please try again."], color="warning")

    if df.empty:
        return html.Em("No quality report rows yet.")

    rows = []
    for _, r in df.iterrows():
        try:
            pct = float(r["true_missing_pct"]) if r["true_missing_pct"] not in (None, "", "None") else 0
        except (TypeError, ValueError):
            pct = 0
        try:
            r["true_missing_count"] = int(float(r.get("true_missing_count", 0) or 0))
            r["total_rows"] = int(float(r.get("total_rows", 0) or 0))
        except (TypeError, ValueError):
            pass
        color = _completeness_color(pct)
        rows.append(
            dbc.ListGroupItem(
                [
                    dbc.Row(
                        [
                            dbc.Col(html.Strong(r["column_name"]), md=3),
                            dbc.Col(
                                dbc.Progress(
                                    value=max(0, 100 - pct),
                                    color=color,
                                    label=f"{max(0, 100 - pct):.0f}% complete",
                                ),
                                md=5,
                            ),
                            dbc.Col(
                                html.Small(
                                    f"{r['true_missing_count']} of {r['total_rows']} missing",
                                    className="text-muted",
                                ),
                                md=2,
                            ),
                            dbc.Col(
                                dbc.Badge(
                                    f"{r['consistency_issues']} issues",
                                    color="warning" if r["consistency_issues"] else "light",
                                    text_color="dark" if not r["consistency_issues"] else None,
                                ),
                                md=2,
                            ),
                        ],
                        align="center",
                    ),
                    html.Small(r["recommendation"], className="text-muted d-block mt-1"),
                ]
            )
        )
    return dbc.ListGroup(rows)
