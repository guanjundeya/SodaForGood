import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output
import plotly.express as px
import plotly.graph_objects as go

from db import query_df

DESERT_QUERY = """
SELECT nfhs_district, nfhs_state,
       population_2011, facility_count, hospital_count,
       hospital_count_trusted, avg_trust_score,
       health_burden_index, hospital_supply_index, desert_score,
       desert_tier, specialty_tags_present, specialty_tags_missing,
       data_gap_reason
FROM district_desert_scores
ORDER BY
  CASE desert_tier
    WHEN 'Confirmed Desert' THEN 1
    WHEN 'Likely Desert'    THEN 2
    WHEN 'Data Gap'         THEN 3
    WHEN 'Adequate'         THEN 4
    ELSE 5
  END,
  desert_score DESC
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
                                            "Desert Score = Health Burden Index − Hospital Supply Index",
                                            className="fw-bold",
                                        ),
                                        html.Small(
                                            "Health Burden: mean of anaemia, diabetes, hypertension, "
                                            "unmet family-planning need, inverse institutional birth rate, "
                                            "inverse cervical screening (NFHS-5 DOUBLE indicators).",
                                            className="d-block text-muted",
                                        ),
                                        html.Small(
                                            "Hospital Supply: min(trusted hospitals per 100k / 5, 1.0) — "
                                            "only facilityTypeId='hospital' with overall_score ≥ 40.",
                                            className="d-block text-muted",
                                        ),
                                        html.Hr(),
                                        html.Small(
                                            "Tier order: Confirmed Desert → Likely Desert → "
                                            "Data Gap → Adequate. Data Gap is the honest 'we don't know' "
                                            "label for districts with no facilities or no NFHS sample.",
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

    top20 = df[df["desert_tier"].isin(["Confirmed Desert", "Likely Desert"])].head(20).copy()
    if top20.empty:
        top20 = df.head(20).copy()
    top20["label"] = top20["nfhs_district"].fillna("") + ", " + top20["nfhs_state"].fillna("")
    fig = px.bar(
        top20,
        x="desert_score",
        y="label",
        orientation="h",
        color="desert_tier",
        color_discrete_map=TIER_COLORS,
        hover_data={"facility_count": True, "hospital_count_trusted": True,
                    "avg_trust_score": ":.0f",
                    "health_burden_index": ":.2f", "hospital_supply_index": ":.2f",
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

    display_cols = [
        "desert_tier", "nfhs_district", "nfhs_state",
        "facility_count", "hospital_count_trusted", "avg_trust_score",
        "health_burden_index", "hospital_supply_index", "desert_score",
        "data_gap_reason",
    ]
    table_df = df[display_cols].copy()
    for col in ("desert_score", "health_burden_index", "hospital_supply_index"):
        table_df[col] = table_df[col].astype(float).round(3)
    table_df["avg_trust_score"] = table_df["avg_trust_score"].astype(float).round(0)
    table = dbc.Table.from_dataframe(
        table_df,
        striped=True,
        bordered=False,
        hover=True,
        responsive=True,
        size="sm",
    )
    return fig, table
