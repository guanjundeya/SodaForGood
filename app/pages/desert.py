"""Medical Desert Planner (T2) — `/desert`

Per `docs/track2-plan.md`: one page, three components:
  1. India choropleth coloured by desert tier (the glance).
  2. Ranked district table (the read).
  3. Drill-down panel — health-burden bars + hospital list + specialty chips.

Click on a map district or a table row updates the drill-down store.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import ALL, Input, Output, State, callback, ctx, dash_table, dcc, html, no_update

from components.facility_card import render_compact
from db import query, query_df


# --- GeoJSON loading + name reconciliation -----------------------------------

GEOJSON_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "india_districts.geojson",
)


def _norm(s):
    """Normalize a district / state name for matching."""
    if not s:
        return ""
    s = str(s).upper().strip()
    s = s.replace("&", " AND ")
    s = re.sub(r"[._\-/]+", " ", s)
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


# Manual NFHS → GeoJSON name aliases (state-norm, nfhs-district-norm) → geojson-district-norm
_DISTRICT_ALIASES = {
    ("MAHARASTRA", "AHMADNAGAR"): "AHMEDNAGAR",
    ("GUJARAT",    "AHMADABAD"):  "AHMEDABAD",
    ("MAHARASTRA", "BID"):        "BEED",
    ("MAHARASTRA", "BULDANA"):    "BULDHANA",
    ("MAHARASTRA", "GONDIYA"):    "GONDIA",
    ("GUJARAT",    "DOHAD"):      "DAHOD",
    ("GUJARAT",    "KACHCHH"):    "KUTCH",
    ("GUJARAT",    "PANCH MAHALS"): "PANCHMAHAL",
    ("RAJASTHAN",  "JHUNJHUNUN"): "JHUNJHUNU",
    ("RAJASTHAN",  "CHITTAURGARH"): "CHITTORGARH",
    ("RAJASTHAN",  "DHAULPUR"):   "DHOLPUR",
    ("RAJASTHAN",  "JALOR"):      "JALORE",
    ("KARNATAKA",  "BANGALORE"):  "BENGALURU URBAN",
    ("KARNATAKA",  "BANGALORE RURAL"): "BENGALURU RURAL",
    ("KARNATAKA",  "MYSORE"):     "MYSURU",
    ("KARNATAKA",  "BELGAUM"):    "BELAGAVI",
    ("KARNATAKA",  "BELLARY"):    "BALLARI",
    ("KARNATAKA",  "GULBARGA"):   "KALABURAGI",
    ("KARNATAKA",  "BIJAPUR"):    "VIJAYAPURA",
    ("KARNATAKA",  "SHIMOGA"):    "SHIVAMOGGA",
    ("KARNATAKA",  "TUMKUR"):     "TUMAKURU",
    ("KARNATAKA",  "CHIKMAGALUR"): "CHIKKAMAGALURU",
    ("WEST BENGAL", "HAORA"):     "HOWRAH",
    ("WEST BENGAL", "HUGLI"):     "HOOGHLY",
    ("WEST BENGAL", "PURULIYA"):  "PURULIA",
    ("WEST BENGAL", "MALDAH"):    "MALDA",
    ("WEST BENGAL", "DARJILING"): "DARJEELING",
    ("WEST BENGAL", "KOCH BIHAR"): "COOCH BEHAR",
    ("WEST BENGAL", "DINAJPUR UTTAR"): "UTTAR DINAJPUR",
    ("WEST BENGAL", "NORTH TWENTY FOUR PARGANA"): "NORTH 24 PARGANAS",
    ("WEST BENGAL", "SOUTH TWENTY FOUR PARGANA"): "SOUTH 24 PARGANAS",
    ("KERALA",     "KASARAGOD"):  "KASARGOD",
    ("PUNJAB",     "MUKTSAR"):    "SRI MUKTSAR SAHIB",
    ("PUNJAB",     "S.A.S NAGAR"): "SAS NAGAR",
    ("PUNJAB",     "FIROZEPUR"):  "FIROZPUR",
    ("ODISHA",     "BALESHWAR"):  "BALESORE",
    ("ODISHA",     "ANUGUL"):     "ANGUL",
    ("ODISHA",     "BAUDH"):      "BOUDH",
    ("ODISHA",     "DEBAGARH"):   "DEOGARH",
    ("ODISHA",     "JAJAPUR"):    "JAJPUR",
    ("ODISHA",     "JAGATSINGHAPUR"): "JAGATSINGHPUR",
    ("ODISHA",     "KENDUJHAR"):  "KEONJHAR",
    ("ODISHA",     "SUBARNAPUR"): "SONEPUR",
    ("BIHAR",      "PASHCHIM CHAMPARAN"): "WEST CHAMPARAN",
    ("BIHAR",      "PURBA CHAMPARAN"):    "EAST CHAMPARAN",
    ("JHARKHAND",  "PASHCHIMI SINGHBHUM"): "WEST SINGHBHUM",
    ("JHARKHAND",  "PURBI SINGHBHUM"):    "EAST SINGHBHUM",
    ("UTTAR PRADESH", "ALLAHABAD"): "PRAYAGRAJ",
    ("UTTAR PRADESH", "FAIZABAD"):  "AYODHYA",
    ("ANDAMAN AND NICOBAR ISLANDS", "NICOBARS"): "NICOBAR",
    ("ANDAMAN AND NICOBAR ISLANDS", "SOUTH ANDAMAN"): "SOUTH ANDAMANS",
    ("ANDAMAN AND NICOBAR ISLANDS", "NORTH AND MIDDLE ANDAMAN"): "NORTH AND MIDDLE ANDAMANS",
    # GeoJSON has a single 'Delhi' feature; all NCT sub-districts collapse to it
    ("NCT OF DELHI", "NORTH EAST"): "DELHI",
    ("NCT OF DELHI", "NORTH WEST"): "DELHI",
    ("NCT OF DELHI", "SOUTH WEST"): "DELHI",
    ("NCT OF DELHI", "SOUTH EAST"): "DELHI",
    ("NCT OF DELHI", "CENTRAL"):    "DELHI",
    ("NCT OF DELHI", "EAST"):       "DELHI",
    ("NCT OF DELHI", "NORTH"):      "DELHI",
    ("NCT OF DELHI", "SOUTH"):      "DELHI",
    ("NCT OF DELHI", "WEST"):       "DELHI",
    ("NCT OF DELHI", "NEW DELHI"):  "DELHI",
    ("NCT OF DELHI", "SHAHDARA"):   "DELHI",
}

_STATE_ALIASES = {
    "MAHARASTRA": "MAHARASHTRA",
    "DADRA AND NAGAR HAVELI AND DAMAN AND DIU": "DADRA AND NAGAR HAVELI",
    "NCT OF DELHI": "DELHI",
}

# Extra aliases keyed by already-normalized district name
_DISTRICT_ALIASES.update({
    ("ANDHRA PRADESH", "Y S R"):              "Y S R KADAPA",
    ("WEST BENGAL",    "PASCHIM BARDDHAMAN"): "PASCHIM BARDHAMAN",
})

# Normalize all alias keys + values up-front so lookup is consistent regardless
# of the casing/punctuation used when authoring this dict.
_DISTRICT_ALIASES = {
    (_norm(state), _norm(d_in)): _norm(d_out)
    for (state, d_in), d_out in _DISTRICT_ALIASES.items()
}


@lru_cache(maxsize=1)
def _load_geojson():
    """Load and filter to district-level features. Inject `feature_id` into properties
    so the choropleth has a stable, collision-free locations key
    (`{state-norm}::{district-norm}`)."""
    with open(GEOJSON_PATH) as f:
        gj = json.load(f)
    seen = set()
    feats = []
    for f in gj.get("features", []):
        p = f["properties"]
        if "district" not in p:
            continue
        fid = f"{_norm(p.get('st_nm'))}::{_norm(p.get('district'))}"
        if fid in seen:
            continue  # drop the 2 duplicate (state, district) features
        seen.add(fid)
        p["feature_id"] = fid
        feats.append(f)
    return {"type": "FeatureCollection", "features": feats}


@lru_cache(maxsize=1)
def _district_lookup():
    """(state-norm, district-norm) → feature_id."""
    gj = _load_geojson()
    by_full = {}
    for f in gj["features"]:
        p = f["properties"]
        s = _norm(p.get("st_nm"))
        d = _norm(p.get("district"))
        by_full[(s, d)] = p["feature_id"]
    return by_full, None  # second slot kept for backwards compat


def _resolve_dt_code(nfhs_state, nfhs_district):
    by_full, _ = _district_lookup()
    s = _norm(nfhs_state)
    d = _norm(nfhs_district)
    s_alias = _STATE_ALIASES.get(s, s)

    d_alias = _DISTRICT_ALIASES.get((s, d))  # already normalized
    for s_try in (s, s_alias):
        if (s_try, d) in by_full:
            return by_full[(s_try, d)]
        if d_alias and (s_try, d_alias) in by_full:
            return by_full[(s_try, d_alias)]

    return None


# --- Tier metadata -----------------------------------------------------------

TIER_COLORS = {
    "Confirmed Desert": "#E53E3E",
    "Likely Desert":    "#ED8936",
    "Data Gap":         "#A0AEC0",
    "Adequate":         "#38A169",
}
TIER_BADGE_COLOR = {
    "Confirmed Desert": "danger",
    "Likely Desert":    "warning",
    "Data Gap":         "secondary",
    "Adequate":         "success",
}
TIER_ORDER = ["Confirmed Desert", "Likely Desert", "Data Gap", "Adequate"]


# --- Queries -----------------------------------------------------------------

DESERT_QUERY = """
SELECT nfhs_district, nfhs_state,
       population_2011, facility_count, hospital_count,
       hospital_count_trusted, clinic_count,
       hospitals_per_100k, avg_trust_score, public_hospital_share,
       health_burden_index, hospital_supply_index, desert_score,
       desert_tier, specialty_tags_present, specialty_tags_missing,
       data_gap_reason
FROM district_desert_scores
"""

DRILLDOWN_FACILITIES_QUERY = """
SELECT f.facility_pk, f.name, f.facilityTypeId, f.operatorTypeId,
       f.address_city, f.address_stateOrRegion, f.geo_confidence,
       f.capability_clean, f.specialty_tags,
       t.overall_score, t.band, t.n_sources, t.n_fields_populated_key
FROM facilities_enriched f
LEFT JOIN trust_scores t ON f.facility_pk = t.facility_pk
WHERE LOWER(f.facilityTypeId) = 'hospital'
  AND UPPER(TRIM(f.nfhs_district)) = UPPER(TRIM(%s))
  AND UPPER(TRIM(f.nfhs_state))    = UPPER(TRIM(%s))
  AND t.overall_score >= 40
ORDER BY t.overall_score DESC NULLS LAST
LIMIT 25
"""

DRILLDOWN_NFHS_QUERY = """
SELECT *
FROM workspace.facilitylens_silver.nfhs_district
WHERE UPPER(TRIM(district_name)) = UPPER(TRIM(%s))
  AND UPPER(TRIM(state_ut))      = UPPER(TRIM(%s))
LIMIT 1
"""


# --- Static UI bits ----------------------------------------------------------

HOWTO_STRIP = html.Div(
    [
        html.Div("What you can do here", className="howto-title"),
        html.Ol(
            [
                html.Li("Click a red or orange district on the map (or pick from the list)."),
                html.Li("Read its health burden + how many trusted hospitals exist there."),
                html.Li("See specialty gaps and trusted-hospital options for surgical missions."),
            ]
        ),
    ],
    className="howto-strip",
)

WHY_THESE_TIERS = dbc.Card(
    dbc.CardBody(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Strong("Why four tiers, not one number? "),
                            html.Span(
                                "We refuse to confuse \"no facilities crawled\" with \"no need.\" ",
                                className="text-muted small",
                            ),
                            html.Br(),
                            html.Span(
                                "Confirmed Desert (red) — high health burden, trusted hospitals "
                                "exist but they're outnumbered. ",
                                className="text-muted small",
                            ),
                            html.Span(
                                "Likely Desert (orange) — ≤2 trusted hospitals in a high-burden "
                                "district. ",
                                className="text-muted small",
                            ),
                            html.Span(
                                "Data Gap (grey) — we don't have enough data to score this "
                                "district yet (no facility match or no NFHS sample). ",
                                className="text-muted small",
                            ),
                            html.Span(
                                "Adequate (green) — supply matches need.",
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
    className="mb-3 border-start border-warning border-3 shadow-sm",
)


# --- Layout ------------------------------------------------------------------

def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-map-marked-alt me-2"), "Medical Desert Planner"],
                className="mb-1",
            ),
            html.P(
                "Where to send the next surgical team. Districts coloured by tier — "
                "click a district on the map (or a row in the table) to see the evidence.",
                className="text-muted mb-2",
            ),
            HOWTO_STRIP,
            WHY_THESE_TIERS,
            dcc.Store(id="desert-selected-store"),
            dbc.Row(
                [
                    dbc.Col(
                        dcc.Loading(
                            dcc.Graph(
                                id="desert-map",
                                style={"height": "60vh"},
                                config={"displayModeBar": False, "scrollZoom": False},
                            ),
                            type="circle",
                            color="#2B6CB0",
                        ),
                        md=7,
                    ),
                    dbc.Col(
                        [
                            html.H6("Tier legend", className="mb-2"),
                            html.Div(
                                [
                                    dbc.Badge(t, color=TIER_BADGE_COLOR[t], className="me-1 mb-1")
                                    for t in TIER_ORDER
                                ],
                                className="mb-3",
                            ),
                            html.H6("Top deserts to investigate", className="mb-2"),
                            html.Small(
                                "All Confirmed + Likely Deserts. "
                                "Click a row to drill down.",
                                className="text-muted d-block mb-2",
                            ),
                            dcc.Store(id="desert-top-data"),
                            dcc.Store(id="desert-top-page", data=1),
                            dcc.Loading(
                                html.Div(id="desert-top-list"),
                                type="dot",
                                color="#2B6CB0",
                            ),
                            dbc.ButtonGroup(
                                [
                                    dbc.Button(
                                        html.I(className="fas fa-chevron-left"),
                                        id="desert-top-prev",
                                        color="outline-secondary",
                                        size="sm",
                                        disabled=True,
                                    ),
                                    dbc.Button(
                                        "—",
                                        id="desert-top-page-label",
                                        color="light",
                                        size="sm",
                                        disabled=True,
                                        style={"pointerEvents": "none", "minWidth": "120px"},
                                    ),
                                    dbc.Button(
                                        html.I(className="fas fa-chevron-right"),
                                        id="desert-top-next",
                                        color="outline-secondary",
                                        size="sm",
                                        disabled=True,
                                    ),
                                ],
                                className="mt-2",
                                size="sm",
                            ),
                            html.Div(id="desert-coverage-note", className="small text-muted mt-3"),
                        ],
                        md=5,
                    ),
                ],
            ),
            html.Hr(className="my-3"),
            html.H5("All districts", className="mt-2 mb-2"),
            html.Small(
                "Sort or filter any column · click a row to drill down.",
                className="text-muted d-block mb-2",
            ),
            dcc.Loading(
                html.Div(id="desert-table-container"),
                type="circle",
                color="#2B6CB0",
            ),
            html.Hr(className="my-3"),
            html.Div(id="desert-drilldown"),
        ],
        fluid=True,
    )


# --- Data prep helpers -------------------------------------------------------

def _prepare_dataframe(df):
    df = df.copy()
    for col in ("hospitals_per_100k", "avg_trust_score", "public_hospital_share",
                "health_burden_index", "hospital_supply_index", "desert_score"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df["dt_code"] = df.apply(
        lambda r: _resolve_dt_code(r["nfhs_state"], r["nfhs_district"]), axis=1
    )
    return df


def _build_choropleth(df):
    geo = _load_geojson()
    plot_df = df.dropna(subset=["dt_code"]).copy()
    if plot_df.empty:
        return go.Figure(layout={"title": "No districts could be matched to the map."})

    plot_df["desert_tier"] = pd.Categorical(plot_df["desert_tier"], categories=TIER_ORDER, ordered=True)
    plot_df["district_label"] = plot_df["nfhs_district"].fillna("").str.title()
    plot_df["state_label"]    = plot_df["nfhs_state"].fillna("").str.title()

    fig = px.choropleth(
        plot_df,
        geojson=geo,
        locations="dt_code",
        featureidkey="properties.feature_id",
        color="desert_tier",
        color_discrete_map=TIER_COLORS,
        category_orders={"desert_tier": TIER_ORDER},
        custom_data=[
            "nfhs_district", "nfhs_state", "desert_tier",
            "desert_score", "hospital_count_trusted", "health_burden_index",
            "district_label", "state_label",
        ],
    )
    fig.update_traces(
        hovertemplate=(
            "<b>%{customdata[6]}</b><br>"
            "%{customdata[7]}<br>"
            "Tier: %{customdata[2]}<br>"
            "Desert score: %{customdata[3]:.2f}<br>"
            "Trusted hospitals: %{customdata[4]}<br>"
            "Health burden: %{customdata[5]:.2f}"
            "<extra></extra>"
        )
    )
    fig.update_geos(
        fitbounds="locations",
        visible=False,
        projection={"type": "mercator"},
    )
    fig.update_layout(
        margin={"l": 0, "r": 0, "t": 10, "b": 0},
        legend={"title": "Tier", "orientation": "v", "y": 0.5},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#4A5568"),
    )
    return fig


TOP_DESERTS_PAGE_SIZE = 8


def _top_deserts_data(df):
    """Return all Confirmed + Likely Desert districts, ranked.

    Confirmed Deserts always rank above Likely Deserts in the planner's eyes
    (verified phantom-data, not just sparse). Sort by tier first, then by
    desert_score within tier — otherwise high-burden Likely Deserts (~0.43)
    would crowd out the rarer Confirmed Deserts (~0.37).
    """
    sub = df[df["desert_tier"].isin(["Confirmed Desert", "Likely Desert"])].copy()
    if sub.empty:
        return []
    sub["_tier_rank"] = sub["desert_tier"].map(
        {"Confirmed Desert": 0, "Likely Desert": 1}
    )
    sub = sub.sort_values(["_tier_rank", "desert_score"], ascending=[True, False])
    return sub[
        [
            "desert_tier", "nfhs_district", "nfhs_state",
            "desert_score", "hospital_count_trusted", "health_burden_index",
        ]
    ].to_dict("records")


def _render_top_deserts_page(rows, page):
    if not rows:
        return (
            html.Em(
                "No 'Confirmed Desert' or 'Likely Desert' districts in the current data.",
                className="text-muted small",
            ),
            "—",
            True, True,
        )
    total = len(rows)
    max_pages = max(1, (total + TOP_DESERTS_PAGE_SIZE - 1) // TOP_DESERTS_PAGE_SIZE)
    page = max(1, min(page or 1, max_pages))
    start = (page - 1) * TOP_DESERTS_PAGE_SIZE
    end = start + TOP_DESERTS_PAGE_SIZE
    items = []
    for r in rows[start:end]:
        district = str(r["nfhs_district"])
        state    = str(r["nfhs_state"])
        items.append(
            dbc.ListGroupItem(
                [
                    html.Div(
                        [
                            dbc.Badge(
                                r["desert_tier"],
                                color=TIER_BADGE_COLOR[r["desert_tier"]],
                                className="me-2",
                            ),
                            html.Strong(district.title()),
                            html.Small(f" · {state.title()}",
                                       className="text-muted ms-1"),
                        ],
                        className="d-flex align-items-center flex-wrap",
                    ),
                    html.Small(
                        f"score {float(r['desert_score']):.2f} · "
                        f"{int(r['hospital_count_trusted'] or 0)} trusted hospital"
                        f"{'s' if (r['hospital_count_trusted'] or 0) != 1 else ''} · "
                        f"burden {float(r['health_burden_index'] or 0):.2f}",
                        className="text-muted",
                    ),
                ],
                action=True,
                id={"type": "desert-top-item", "district": district, "state": state},
                style={"cursor": "pointer"},
            )
        )
    label = f"Page {page} of {max_pages} · {total} districts"
    return dbc.ListGroup(items, flush=True), label, page <= 1, page >= max_pages


def _build_table(df):
    cols = [
        "desert_tier", "nfhs_district", "nfhs_state", "desert_score",
        "health_burden_index", "hospitals_per_100k", "avg_trust_score",
        "hospital_count_trusted", "public_hospital_share",
    ]
    table_df = df[cols].copy()
    table_df["nfhs_district_display"] = table_df["nfhs_district"].fillna("").str.title()
    table_df["nfhs_state_display"]    = table_df["nfhs_state"].fillna("").str.title()
    for col in ("desert_score", "health_burden_index", "hospitals_per_100k",
                "avg_trust_score", "public_hospital_share"):
        table_df[col] = pd.to_numeric(table_df[col], errors="coerce").round(2)
    # Default sort: deserts first, then highest desert_score
    table_df["_tier_order"] = table_df["desert_tier"].map(
        {t: i for i, t in enumerate(TIER_ORDER)}
    ).fillna(99)
    table_df = table_df.sort_values(["_tier_order", "desert_score"], ascending=[True, False])
    table_df = table_df.drop(columns=["_tier_order"])

    return dash_table.DataTable(
        id="desert-table",
        data=table_df.to_dict("records"),
        columns=[
            {"name": "Tier",                              "id": "desert_tier"},
            {"name": "District",                          "id": "nfhs_district_display"},
            {"name": "State",                             "id": "nfhs_state_display"},
            {"name": "Need score",                        "id": "desert_score",          "type": "numeric"},
            {"name": "Health burden (NFHS-5)",            "id": "health_burden_index",   "type": "numeric"},
            {"name": "Trusted hospitals / 100k",          "id": "hospitals_per_100k",    "type": "numeric"},
            {"name": "Avg trust score",                   "id": "avg_trust_score",       "type": "numeric"},
            {"name": "Trusted hospitals",                 "id": "hospital_count_trusted", "type": "numeric"},
            {"name": "Public hospitals (share)",          "id": "public_hospital_share", "type": "numeric"},
        ],
        page_size=15,
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"fontFamily": "Inter, sans-serif", "fontSize": "0.85rem", "padding": "6px"},
        style_header={"fontWeight": "600", "backgroundColor": "#F7FAFC"},
        style_data_conditional=[
            {"if": {"filter_query": '{desert_tier} = "Confirmed Desert"'},
             "backgroundColor": "#FFF5F5", "color": "#9B2C2C"},
            {"if": {"filter_query": '{desert_tier} = "Likely Desert"'},
             "backgroundColor": "#FFFAF0", "color": "#9C4221"},
            {"if": {"filter_query": '{desert_tier} = "Data Gap"'},
             "backgroundColor": "#EDF2F7", "color": "#4A5568"},
            {"if": {"filter_query": '{desert_tier} = "Adequate"'},
             "backgroundColor": "#F0FFF4", "color": "#276749"},
        ],
    )


# --- Callbacks ---------------------------------------------------------------

# Cache the prepared desert artifacts (figure + table + top-rows + coverage)
# so navigating away from /desert and back doesn't re-build them. The DB
# layer caches the raw query for `db.CACHE_TTL`; this caches the heavier
# Plotly + DataTable construction and the per-row dt_code reconciliation
# (709 districts × _resolve_dt_code lookups) on top of it.
import time

_DESERT_CACHE = {"ts": 0.0, "payload": None}
_DESERT_CACHE_TTL = 600  # seconds — same horizon as db.CACHE_TTL


def _build_desert_payload():
    df = query_df(DESERT_QUERY)
    if df.empty:
        return (
            go.Figure(layout={"title": "No desert scores yet."}),
            [],
            html.Em("No data"),
            "",
        )

    df = _prepare_dataframe(df)
    fig = _build_choropleth(df)
    top_rows = _top_deserts_data(df)
    table = _build_table(df)

    matched = int(df["dt_code"].notna().sum())
    total = len(df)
    coverage = (
        f"Map coverage: {matched}/{total} districts matched to GeoJSON "
        f"({100 * matched / total:.0f}%). Unmatched districts are present in the "
        "table below — district-name reconciliation between NFHS-5 and Census 2011 "
        "boundaries is ongoing."
    )
    return fig, top_rows, table, coverage


@callback(
    Output("desert-map",            "figure"),
    Output("desert-top-data",       "data"),
    Output("desert-top-page",       "data"),
    Output("desert-table-container", "children"),
    Output("desert-coverage-note",  "children"),
    Input("url", "pathname"),
)
def _load_desert(pathname):
    if pathname != "/desert":
        return no_update, no_update, no_update, no_update, no_update

    now = time.time()
    cached = _DESERT_CACHE.get("payload")
    if cached and (now - _DESERT_CACHE["ts"]) < _DESERT_CACHE_TTL:
        fig, top_rows, table, coverage = cached
        # Don't reset the page index on cache hit — keep wherever the user was.
        return fig, top_rows, no_update, table, coverage

    try:
        fig, top_rows, table, coverage = _build_desert_payload()
    except Exception as exc:
        print(f"[desert] Query failed: {exc}")
        empty = go.Figure(layout={"title": f"Query failed: {exc}"})
        return empty, [], 1, dbc.Alert(f"Query failed: {exc}", color="danger"), ""

    _DESERT_CACHE["payload"] = (fig, top_rows, table, coverage)
    _DESERT_CACHE["ts"] = now
    return fig, top_rows, 1, table, coverage


@callback(
    Output("desert-top-list",       "children"),
    Output("desert-top-page-label", "children"),
    Output("desert-top-prev",       "disabled"),
    Output("desert-top-next",       "disabled"),
    Input("desert-top-data", "data"),
    Input("desert-top-page", "data"),
)
def _render_top_list(rows, page):
    return _render_top_deserts_page(rows or [], page or 1)


@callback(
    Output("desert-top-page", "data", allow_duplicate=True),
    Input("desert-top-prev", "n_clicks"),
    Input("desert-top-next", "n_clicks"),
    State("desert-top-page", "data"),
    State("desert-top-data", "data"),
    prevent_initial_call=True,
)
def _paginate_top(_prev, _next, current_page, rows):
    triggered = ctx.triggered_id
    page = current_page or 1
    rows = rows or []
    max_pages = max(1, (len(rows) + TOP_DESERTS_PAGE_SIZE - 1) // TOP_DESERTS_PAGE_SIZE)
    if triggered == "desert-top-prev":
        return max(1, page - 1)
    if triggered == "desert-top-next":
        return min(max_pages, page + 1)
    return no_update


@callback(
    Output("desert-selected-store", "data"),
    Input("desert-map", "clickData"),
    Input("desert-table", "active_cell"),
    Input({"type": "desert-top-item", "district": ALL, "state": ALL}, "n_clicks"),
    State("desert-table", "derived_virtual_data"),
    prevent_initial_call=True,
)
def _set_selected(map_click, active_cell, _top_clicks, table_data):
    triggered = ctx.triggered_id
    if isinstance(triggered, dict) and triggered.get("type") == "desert-top-item":
        if any(_top_clicks or []):
            return {
                "district": str(triggered.get("district", "")),
                "state":    str(triggered.get("state", "")),
            }
        return no_update
    if triggered == "desert-map" and map_click and map_click.get("points"):
        cd = map_click["points"][0].get("customdata") or []
        if len(cd) >= 2:
            return {"district": cd[0], "state": cd[1]}
    if triggered == "desert-table" and active_cell and table_data:
        row_idx = active_cell.get("row")
        if row_idx is not None and 0 <= row_idx < len(table_data):
            row = table_data[row_idx]
            # We sorted/filtered display columns; need to re-uppercase to match SQL
            return {
                "district": str(row.get("nfhs_district_display", "")).upper(),
                "state":    str(row.get("nfhs_state_display", "")).upper(),
            }
    return no_update


@callback(
    Output("desert-drilldown", "children"),
    Input("desert-selected-store", "data"),
)
def _render_drilldown(selected):
    if not selected:
        return dbc.Alert(
            [
                html.I(className="fas fa-hand-pointer me-2"),
                "Select a district on the map or table above to see the evidence — ",
                "health burden, trusted hospitals, and specialty coverage.",
            ],
            color="light",
            className="mb-3 border",
        )

    district = selected.get("district")
    state    = selected.get("state")
    if not district or not state:
        return no_update

    # 1. Lookup top-level metrics from the desert query (re-fetch — cheap due to db.py cache)
    try:
        gold_rows = query(
            "SELECT * FROM district_desert_scores WHERE nfhs_district = %s AND nfhs_state = %s",
            (district, state),
        )
    except Exception as exc:
        return dbc.Alert(f"Drill-down failed: {exc}", color="danger")
    if not gold_rows:
        return dbc.Alert(
            f"No desert record for {district.title()}, {state.title()}.",
            color="warning",
        )
    gold = gold_rows[0]

    tier = gold.get("desert_tier") or "—"
    tier_color = TIER_BADGE_COLOR.get(tier, "secondary")

    # 2. Pull NFHS health burden indicators (best-effort; silver schema is exact column names below)
    nfhs_row = None
    try:
        nfhs_rows = query(DRILLDOWN_NFHS_QUERY, (district, state))
        if nfhs_rows:
            nfhs_row = nfhs_rows[0]
    except Exception as exc:
        print(f"[desert] NFHS detail lookup failed: {exc}")

    burden_bars = _render_burden_bars(nfhs_row, gold)

    # 3. Specialty roll-up
    present = gold.get("specialty_tags_present") or []
    missing = gold.get("specialty_tags_missing") or []
    if isinstance(present, str):
        try: present = json.loads(present)
        except Exception: present = []
    if isinstance(missing, str):
        try: missing = json.loads(missing)
        except Exception: missing = []

    present_chips = [dbc.Badge(s, color="success", className="me-1 mb-1") for s in present] or \
                    [html.Em("none tagged", className="text-muted small")]
    missing_chips = [dbc.Badge(s, color="light", text_color="dark", className="me-1 mb-1") for s in missing] or \
                    [html.Em("all 12 buckets present", className="text-muted small")]

    # 4. Trusted hospital list
    try:
        rows = query(DRILLDOWN_FACILITIES_QUERY, (district, state))
    except Exception as exc:
        rows = []
        print(f"[desert] Hospital list failed: {exc}")

    if rows:
        trust_keys = {"overall_score", "band", "n_sources", "n_fields_populated_key"}
        hospital_items = [
            render_compact(
                {k: v for k, v in r.items() if k not in trust_keys},
                {k: r.get(k) for k in trust_keys},
            )
            for r in rows
        ]
        hospital_block = dbc.ListGroup(hospital_items, flush=True, className="mb-3")
    else:
        hospital_block = dbc.Alert(
            "No trusted hospitals (overall_score ≥ 40) matched to this district. "
            "This is consistent with the tier label.",
            color="light",
            className="border",
        )

    pop = gold.get("population_2011")
    fac_count = gold.get("facility_count") or 0
    hosp_count = gold.get("hospital_count") or 0
    hosp_trusted = gold.get("hospital_count_trusted") or 0
    clinic_count = gold.get("clinic_count") or 0
    avg_trust = gold.get("avg_trust_score")

    summary_pills = [
        dbc.Badge(tier, color=tier_color, className="me-2 fs-6"),
        dbc.Badge(f"Pop. {int(pop):,}" if pop else "Pop. unknown",
                  color="light", text_color="dark", className="me-2"),
        dbc.Badge(f"{int(hosp_trusted)} trusted hospital{'s' if int(hosp_trusted) != 1 else ''}",
                  color="info", className="me-2"),
        dbc.Badge(f"{int(hosp_count)} hospitals total · {int(clinic_count)} clinics",
                  color="light", text_color="dark", className="me-2"),
    ]
    if avg_trust is not None:
        try:
            avg_trust_val = float(avg_trust)
            summary_pills.append(
                dbc.Badge(f"Avg trust {avg_trust_val:.0f}", color="light",
                          text_color="dark", className="me-2")
            )
        except Exception:
            pass

    return dbc.Card(
        dbc.CardBody(
            [
                html.Div(
                    [
                        html.H4(
                            f"{str(district).title()}, {str(state).title()}",
                            className="mb-2 d-inline-block",
                        ),
                    ]
                ),
                html.Div(summary_pills, className="mb-3 flex-wrap"),
                dbc.Row(
                    [
                        dbc.Col(
                            [
                                html.H6("Health burden (NFHS-5)", className="mb-1"),
                                html.Small(
                                    "Burden index = mean of 6 NFHS-5 indicators "
                                    "(anaemia, diabetes, hypertension, unmet family "
                                    "planning; inverse institutional births and cervical "
                                    "screening). Higher = more burden.",
                                    className="text-muted d-block mb-2",
                                ),
                                burden_bars,
                            ],
                            md=5,
                        ),
                        dbc.Col(
                            [
                                html.H6("Specialty coverage", className="mb-2"),
                                html.Div(
                                    [
                                        html.Small(html.Strong("Present: "), className="text-muted"),
                                        html.Div(present_chips, className="mb-2"),
                                        html.Small(html.Strong("Missing: "), className="text-muted"),
                                        html.Div(missing_chips),
                                    ],
                                    className="mb-3",
                                ),
                            ],
                            md=7,
                        ),
                    ]
                ),
                html.Hr(),
                html.H6(
                    f"Trusted hospitals (top {len(rows)} by trust score)",
                    className="mb-2",
                ),
                html.Small(
                    "These are the candidates the planner would consider. "
                    "Click any row for the full evidence-cited detail page.",
                    className="text-muted d-block mb-2",
                ),
                hospital_block,
            ]
        ),
        className="shadow-sm",
    )


def _render_burden_bars(nfhs_row, gold):
    """Render either NFHS-5 indicators (if available) or a single Burden Index bar."""
    if nfhs_row:
        # Real silver schema (from `facilitylens_silver.nfhs_district`):
        #   anaemia_pct, diabetes_pct, hypertension_pct, institutional_birth_pct,
        #   fp_unmet_pct, cervical_screen_pct, health_insurance_pct, women_literacy_pct
        candidates = [
            ("anaemia_pct",            "Anaemia (women)",          "burden"),
            ("diabetes_pct",           "Diabetes / high blood sugar", "burden"),
            ("hypertension_pct",       "Hypertension",             "burden"),
            ("fp_unmet_pct",           "Unmet family planning",    "burden"),
            ("institutional_birth_pct","Institutional births",     "good"),
            ("cervical_screen_pct",    "Cervical screening",       "good"),
        ]
        bars = []
        any_value = False
        for col, label, kind in candidates:
            v = nfhs_row.get(col)
            if v is None:
                continue
            try:
                pct = max(0, min(100, float(v)))
            except (TypeError, ValueError):
                continue
            any_value = True
            # "good" indicators (institutional births, cervical screening) are
            # green-positive — high % is good. "burden" indicators are warning-
            # coloured because high % means worse health.
            bar_color = "success" if kind == "good" else "warning"
            bars.append(
                dbc.Row(
                    [
                        dbc.Col(html.Small(label), md=6),
                        dbc.Col(
                            dbc.Progress(value=pct, color=bar_color, className="mb-1"),
                            md=5,
                        ),
                        dbc.Col(html.Small(f"{pct:.0f}%"), md=1),
                    ],
                    className="mb-1 align-items-center",
                )
            )
        if any_value:
            return html.Div(bars)

    # Fallback — only the gold-level rolled-up index is available
    burden = gold.get("health_burden_index")
    if burden is None:
        return html.Em("No NFHS-5 health indicators for this district.", className="text-muted")
    try:
        pct = max(0, min(100, float(burden) * 100))
    except (TypeError, ValueError):
        pct = 0
    return html.Div(
        [
            html.Small(
                "Component-level NFHS indicators unavailable — showing rolled-up health burden index only.",
                className="text-muted d-block mb-2",
            ),
            dbc.Progress(value=pct, color="warning", label=f"Burden {pct:.0f}%"),
        ]
    )
