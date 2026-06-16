import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output
import plotly.express as px
import plotly.graph_objects as go

from db import query_df

DESERT_QUERY = """
SELECT district_name, state_ut, facility_count,
       avg_trust_score, health_burden_index,
       facility_supply_index, desert_score, desert_tier
FROM district_desert_scores
ORDER BY desert_score DESC
"""

TIER_COLORS = {
    "Confirmed Desert": "#E53E3E",
    "Likely Desert":    "#ED8936",
    "Data Gap":         "#A0AEC0",
    "Adequate":         "#38A169",
}


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-map-marked-alt me-2"), "Step 3: Where Are the Gaps?"],
                className="mb-1",
            ),
            html.P(
                "Districts where health needs are high but verified facility supply is low. "
                "Use this to decide where to deploy medical teams or investigate further.",
                className="text-muted mb-2",
            ),
            dbc.Alert([
                html.I(className="fas fa-lightbulb me-2"),
                html.Strong("Planning guidance: "),
                "Red districts have confirmed supply gaps — consider deploying teams. "
                "Gray districts may have facilities we can't verify — improve data first.",
            ], color="light", className="mb-3 border-start border-warning border-3"),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.H5("Top 20 Medical Deserts"),
                            dcc.Loading(
                                dcc.Graph(id="desert-bar-chart", style={"height": "45vh"}),
                                type="circle",
                                color="#2B6CB0",
                            ),
                        ],
                        md=7,
                    ),
                    dbc.Col(
                        [
                            html.H5("Desert Score Explained"),
                            dbc.Card(
                                dbc.CardBody(
                                    [
                                        html.P(
                                            "Desert Score = Health Burden Index - Facility Supply Index",
                                            className="fw-bold",
                                        ),
                                        html.Small(
                                            "Health Burden: average of anaemia %, diabetes %, hypertension % "
                                            "(from NFHS-5 district data, normalized 0-1)",
                                            className="d-block text-muted",
                                        ),
                                        html.Small(
                                            "Facility Supply: min(facility_count / 20, 1.0) — "
                                            "capped at 20 facilities per district",
                                            className="d-block text-muted",
                                        ),
                                        html.Hr(),
                                        html.Small(
                                            "High positive score = high burden + few facilities = medical desert",
                                            className="text-danger fw-bold",
                                        ),
                                    ]
                                ),
                                className="mb-3",
                            ),
                            dbc.Card(
                                dbc.CardBody(
                                    [
                                        html.H6("Uncertainty Note"),
                                        html.Small(
                                            "Desert scores combine NFHS-5 survey data (706 districts) with "
                                            "facility pincode joins (94.8% match rate). Districts with "
                                            "'unmatched' facilities may undercount supply.",
                                            className="text-muted",
                                        ),
                                    ]
                                ),
                                color="warning",
                                outline=True,
                            ),
                        ],
                        md=5,
                    ),
                ],
            ),
            html.Hr(),
            html.H5("All Districts", className="mt-3"),
            dcc.Loading(
                html.Div(id="desert-table"),
                type="circle",
                color="#2B6CB0",
            ),
        ],
        fluid=True,
    )


@callback(
    Output("desert-bar-chart", "figure"),
    Output("desert-table", "children"),
    Input("url", "pathname"),
)
def _load_desert(pathname):
    if pathname != "/desert":
        return go.Figure(), ""
    try:
        df = query_df(DESERT_QUERY)
    except Exception as exc:
        return (
            go.Figure(layout={"title": f"Lakebase query failed: {exc}"}),
            dbc.Alert(f"Lakebase query failed: {exc}", color="danger"),
        )

    if df.empty:
        return go.Figure(layout={"title": "No desert scores yet"}), html.Em("No data")

    top20 = df.head(20).copy()
    top20["label"] = top20["district_name"] + ", " + top20["state_ut"]
    fig = px.bar(
        top20,
        x="desert_score",
        y="label",
        orientation="h",
        color="desert_tier",
        color_discrete_map=TIER_COLORS,
        hover_data={"facility_count": True, "avg_trust_score": ":.0f",
                    "health_burden_index": ":.2f", "facility_supply_index": ":.2f",
                    "label": False},
    )
    fig.update_layout(
        yaxis={"categoryorder": "total ascending", "title": ""},
        xaxis={"title": "Desert Score (burden − supply)"},
        margin={"l": 0, "r": 0, "t": 10, "b": 0},
        legend={"title": "Tier"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#4A5568"),
    )

    table = dbc.Table.from_dataframe(
        df.assign(
            desert_score=df["desert_score"].round(3),
            health_burden_index=df["health_burden_index"].round(3),
            facility_supply_index=df["facility_supply_index"].round(3),
            avg_trust_score=df["avg_trust_score"].round(0),
        ),
        striped=True,
        bordered=False,
        hover=True,
        responsive=True,
        size="sm",
    )
    return fig, table
