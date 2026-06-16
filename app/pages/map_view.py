import dash_bootstrap_components as dbc
from dash import html, dcc, callback, Input, Output, no_update
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from db import query_df

MAP_QUERY = """
SELECT
    f.unique_id, f.name, f.latitude, f.longitude,
    f.address_state AS state, f.address_city AS city,
    f.capability, f.geo_confidence,
    t.overall_score, t.n_sources
FROM facilities_enriched f
LEFT JOIN trust_scores t ON f.unique_id = t.facility_id
WHERE f.latitude IS NOT NULL AND f.longitude IS NOT NULL
"""

STATE_LIST_QUERY = """
SELECT DISTINCT address_state AS state
FROM facilities_enriched
WHERE address_state IS NOT NULL AND address_state != 'null'
ORDER BY state
"""


def _trust_tier(score):
    if score is None or score == "" or score == "None":
        return "No Data"
    try:
        score = float(score)
    except (TypeError, ValueError):
        return "No Data"
    if score >= 70:
        return "High Confidence"
    if score >= 40:
        return "Medium"
    return "Low Confidence"


TIER_COLORS = {
    "High Confidence": "#38A169",
    "Medium": "#D69E2E",
    "Low Confidence": "#E53E3E",
    "No Data": "#A0AEC0",
}


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-map-marked-alt me-2"), "Map View"],
                className="mb-1",
            ),
            html.P(
                [
                    "Geographic distribution of facilities, colored by trust tier. Click a marker for details. ",
                    dbc.Badge("Up to 5,000 facilities shown", color="light", text_color="dark"),
                ],
                className="text-muted mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dcc.Dropdown(
                            id="map-state-filter",
                            placeholder="Filter by state...",
                            clearable=True,
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        dbc.Checklist(
                            id="map-tier-filter",
                            options=[
                                {"label": "High Confidence", "value": "High Confidence"},
                                {"label": "Medium", "value": "Medium"},
                                {"label": "Low Confidence", "value": "Low Confidence"},
                            ],
                            value=["High Confidence", "Medium", "Low Confidence"],
                            inline=True,
                        ),
                        md=6,
                    ),
                ],
                className="mb-3",
            ),
            dcc.Loading(dcc.Graph(
                id="facility-map",
                style={"height": "70vh"},
                figure={
                    "data": [],
                    "layout": {
                        "mapbox": {
                            "style": "open-street-map",
                            "center": {"lat": 20.5937, "lon": 78.9629},
                            "zoom": 4,
                        },
                        "margin": {"l": 0, "r": 0, "t": 0, "b": 0},
                    },
                },
            ), type="circle", color="#2B6CB0"),
            html.Div(id="map-click-detail", className="mt-3"),
        ],
        fluid=True,
    )


@callback(
    Output("map-state-filter", "options"),
    Input("url", "pathname"),
)
def _populate_map_states(pathname):
    if pathname != "/map":
        return no_update
    try:
        df = query_df(STATE_LIST_QUERY)
    except Exception:
        return []
    return [{"label": s, "value": s} for s in df["state"].dropna().tolist()]


@callback(
    Output("facility-map", "figure"),
    Input("map-state-filter", "value"),
    Input("map-tier-filter", "value"),
)
def _render_map(state, tiers):
    tiers = tiers or ["High Confidence", "Medium", "Low Confidence"]
    sql = MAP_QUERY
    params = []
    if state:
        sql = sql + " AND f.address_state = %s"
        params.append(state)
    sql = sql + " LIMIT 5000"
    try:
        df = query_df(sql, params=params)
    except Exception:
        return go.Figure(
            layout={
                "mapbox": {"style": "open-street-map", "center": {"lat": 20.5937, "lon": 78.9629}, "zoom": 4},
                "margin": {"l": 0, "r": 0, "t": 30, "b": 0},
                "annotations": [{"text": "Loading facility data...", "showarrow": False, "font": {"size": 16}}],
            }
        )

    if df.empty:
        return go.Figure(layout={"title": "No facilities for this filter"})

    df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce")
    df = df.dropna(subset=["latitude", "longitude"])

    df["tier"] = df["overall_score"].apply(_trust_tier)
    df = df[df["tier"].isin(tiers + ["No Data"])]

    fig = px.scatter_mapbox(
        df,
        lat="latitude",
        lon="longitude",
        color="tier",
        color_discrete_map=TIER_COLORS,
        hover_name="name",
        hover_data={"city": True, "state": True, "overall_score": ":.0f", "n_sources": True,
                    "latitude": False, "longitude": False, "tier": False},
        custom_data=["unique_id"],
        zoom=4,
        height=600,
    )
    fig.update_layout(
        mapbox_style="open-street-map",
        margin={"l": 0, "r": 0, "t": 0, "b": 0},
        legend={"orientation": "h", "y": 1.02, "x": 0},
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#4A5568"),
    )
    return fig


@callback(
    Output("map-click-detail", "children"),
    Input("facility-map", "clickData"),
)
def _on_map_click(click_data):
    if not click_data or not click_data.get("points"):
        return ""
    point = click_data["points"][0]
    custom = point.get("customdata") or []
    if not custom:
        return ""
    facility_id = custom[0]
    return dbc.Alert(
        [
            html.Strong(point.get("hovertext", "")),
            " — ",
            dcc.Link("Open detail →", href=f"/facility/{facility_id}"),
        ],
        color="info",
    )
