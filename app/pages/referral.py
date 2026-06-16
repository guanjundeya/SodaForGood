"""Track 3 — Referral Copilot.

Per `docs/track3-plan.md`. One screen, three input modes (facility / pincode /
state-only), composite-ranked results with a load-bearing "honesty strip" above
them. Three actions per result card persist to `user_reviews`.
"""
from __future__ import annotations

from urllib.parse import parse_qs

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update

import agents
from components.uncertainty_badge import make_badge
from db import current_user, query, write_review


# ──────────────────────────────────────────────────────────────────────────────
# Static lookups
# ──────────────────────────────────────────────────────────────────────────────

_STATES_QUERY = """
SELECT DISTINCT nfhs_state
FROM facilities_enriched
WHERE nfhs_state IS NOT NULL
ORDER BY nfhs_state
"""


def _states():
    try:
        rows = query(_STATES_QUERY)
        return [r["nfhs_state"] for r in rows if r.get("nfhs_state")]
    except Exception as exc:
        print(f"[referral] state list load failed: {exc}")
        return []


def _facility_label(facility_pk: str) -> str | None:
    if not facility_pk:
        return None
    try:
        rows = query(
            "SELECT name, nfhs_state FROM facilities_enriched "
            "WHERE facility_pk = %s LIMIT 1",
            (facility_pk,),
        )
    except Exception:
        return None
    if not rows:
        return None
    name = rows[0].get("name") or facility_pk
    state = rows[0].get("nfhs_state") or ""
    return f"{name} ({state})" if state else name


# ──────────────────────────────────────────────────────────────────────────────
# Static "Why this ranking" banner (mirrors the trust-board / desert banners)
# ──────────────────────────────────────────────────────────────────────────────

HOWTO_STRIP = html.Div(
    [
        html.Div("What you can do here", className="howto-title"),
        html.Ol(
            [
                html.Li("Type a clinical need in plain English and pick a state."),
                html.Li("Read the honesty banner — it tells you upfront if matches are weak."),
                html.Li("Review the top 10 with cited snippets, then shortlist or refer."),
            ]
        ),
    ],
    className="howto-strip",
)

WHY_THIS_RANKING = dbc.Card(
    dbc.CardBody(
        [
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Strong("How we rank — and why we don't hide weak matches. ",
                                        className="me-1"),
                            html.Span(
                                "Three signals, all transparent: ",
                                className="text-muted small",
                            ),
                            html.Span(
                                "Trust (40%) — the same evidence-cited score from the Trust "
                                "Desk; Word match (40%) — semantic similarity between your "
                                "query and the facility's claim text; Distance (20%) — how "
                                "far the facility is from your origin (closer wins). "
                                "Low-trust (Red) facilities lose 30 points; self-contradicting "
                                "records lose 15. Snippets you see are literal substrings — "
                                "no LLM rewrites. If we can't find a high-trust match we say "
                                "so in the banner above the results.",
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
    className="mb-3 border-start border-info border-3 shadow-sm",
)


# ──────────────────────────────────────────────────────────────────────────────
# Layout
# ──────────────────────────────────────────────────────────────────────────────

def layout():
    state_options = [{"label": s.title(), "value": s} for s in _states()]
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-microscope me-2"), "Referral Copilot"],
                className="mb-1",
            ),
            html.P(
                "Find facilities that match a clinical need. Trust score and distance "
                "are shown alongside semantic match — weak result sets surface a banner "
                "instead of being hidden.",
                className="text-muted small mb-2",
            ),
            HOWTO_STRIP,
            WHY_THIS_RANKING,
            dcc.Location(id="referral-url", refresh=False),
            dcc.Store(id="referral-from-facility", data=None),
            dcc.Store(id="referral-results-store", data=None),

            dbc.Card(
                dbc.CardBody(
                    [
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        html.Label("Clinical need", className="small fw-bold mb-1"),
                                        dbc.Input(
                                            id="referral-query",
                                            type="text",
                                            placeholder=(
                                                "e.g. obstetric fistula repair, "
                                                "pediatric cardiac surgery, dialysis"
                                            ),
                                            debounce=False,
                                        ),
                                    ],
                                    md=8,
                                ),
                                dbc.Col(
                                    [
                                        html.Label("State", className="small fw-bold mb-1"),
                                        dcc.Dropdown(
                                            id="referral-state",
                                            options=state_options,
                                            placeholder="Select state…",
                                            clearable=False,
                                        ),
                                    ],
                                    md=4,
                                ),
                            ],
                            className="g-2 mb-3",
                        ),
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        html.Label("From (optional)", className="small fw-bold mb-1"),
                                        dbc.RadioItems(
                                            id="referral-origin-mode",
                                            options=[
                                                {"label": "Another facility", "value": "facility"},
                                                {"label": "Patient's pincode", "value": "pincode"},
                                                {"label": "State only",        "value": "state_only"},
                                            ],
                                            value="state_only",
                                            inline=True,
                                            className="mb-1",
                                        ),
                                        # Always-present pincode input; toggled by display style.
                                        dbc.Input(
                                            id="referral-pincode",
                                            type="text",
                                            placeholder="6-digit pincode (e.g. 560001)",
                                            maxLength=6,
                                            className="mt-1",
                                            style={"maxWidth": "240px", "display": "none"},
                                        ),
                                        html.Div(id="referral-origin-detail", className="small text-muted mt-1"),
                                    ],
                                    md=8,
                                ),
                                dbc.Col(
                                    dbc.Button(
                                        [html.I(className="fas fa-search me-2"), "Search"],
                                        id="referral-search-btn",
                                        color="primary",
                                        className="w-100 mt-3",
                                    ),
                                    md=4,
                                ),
                            ],
                            className="g-2",
                        ),
                    ]
                ),
                className="shadow-sm mb-3",
            ),

            dcc.Loading(
                html.Div(id="referral-output", className="referral-output"),
                type="circle",
                color="#2B6CB0",
            ),
        ],
        fluid=True,
    )


# ──────────────────────────────────────────────────────────────────────────────
# Deep-link handling: /referral?from_facility=<pk>
# ──────────────────────────────────────────────────────────────────────────────

def _parse_from_facility(search: str | None) -> str | None:
    if not search:
        return None
    qs = parse_qs(search.lstrip("?"))
    vals = qs.get("from_facility")
    return vals[0] if vals else None


@callback(
    Output("referral-from-facility", "data"),
    Output("referral-origin-mode", "value"),
    Output("referral-state", "value"),
    Input("referral-url", "search"),
    prevent_initial_call=False,
)
def _hydrate_from_url(search):
    from_pk = _parse_from_facility(search)
    if not from_pk:
        return None, no_update, no_update
    rows = []
    try:
        rows = query(
            "SELECT name, nfhs_state FROM facilities_enriched WHERE facility_pk = %s LIMIT 1",
            (from_pk,),
        )
    except Exception as exc:
        print(f"[referral] failed to hydrate origin facility: {exc}")
    if not rows:
        return None, no_update, no_update
    state = rows[0].get("nfhs_state") or no_update
    return from_pk, "facility", state


# ──────────────────────────────────────────────────────────────────────────────
# Origin-mode toggle: show/hide the pincode input + render origin description
# ──────────────────────────────────────────────────────────────────────────────

@callback(
    Output("referral-pincode", "style"),
    Output("referral-origin-detail", "children"),
    Input("referral-origin-mode", "value"),
    Input("referral-from-facility", "data"),
    prevent_initial_call=False,
)
def _swap_origin_input(mode, from_pk):
    base_style = {"maxWidth": "240px"}
    if mode == "pincode":
        return {**base_style, "display": "block"}, html.Em(
            "We'll rank by distance from the patient's pincode (closer wins).",
            className="text-muted",
        )
    if mode == "facility":
        if from_pk:
            label = _facility_label(from_pk) or from_pk
            return ({**base_style, "display": "none"},
                    html.Span([html.Strong("From: "), label]))
        return ({**base_style, "display": "none"},
                html.Em(
                    "Open this page from a facility's detail card (using the "
                    "“Refer this patient elsewhere” button) to rank by distance "
                    "from that facility.",
                    className="text-muted",
                ))
    return ({**base_style, "display": "none"},
            html.Span(
                "Ranking by trust + word match only — no distance penalty.",
                className="text-muted",
            ))


# ──────────────────────────────────────────────────────────────────────────────
# Search → render
# ──────────────────────────────────────────────────────────────────────────────

def _result_card(idx: int, r: dict):
    facility_pk = r.get("facility_pk") or ""
    name = r.get("name") or "Unknown facility"
    ftype = (r.get("facilityTypeId") or "").title()
    city = r.get("address_city") or ""
    state = r.get("nfhs_state") or ""
    location_bits = [b for b in (city, state.title() if state else "") if b]

    trust = r.get("trust_signal") or 0
    match = r.get("match_signal") or 0
    distance_km = r.get("distance_km")
    distance_label = f"{distance_km:.0f} km" if distance_km is not None else "—"
    snippet = r.get("snippet") or ""
    phone = r.get("primary_phone") or "—"
    addr = r.get("address_line1") or ""
    n_sources = r.get("n_sources") or 0
    n_domains = r.get("n_distinct_domains") or 0
    auth = r.get("has_authoritative_source")
    consistency = r.get("consistency_flag")
    badge = make_badge(
        trust,
        n_sources=n_sources,
        geo_confidence=r.get("geo_confidence") or "matched",
        n_fields=0,
    )

    metrics_row = html.Div(
        [
            html.Span([html.Strong("Trust "), f"{int(round(trust))}/100"], className="me-3"),
            html.Span([html.Strong("Match "), f"{int(round(match))}%"],     className="me-3"),
            html.Span([html.Strong("Distance "), distance_label],          className="me-3"),
        ],
        className="small text-muted",
    )

    extras = []
    if auth:
        extras.append(dbc.Badge("gov / academic source", color="success",
                                className="me-1 fw-normal", pill=True))
    if consistency:
        extras.append(dbc.Badge("⚠ capacity / doctor mismatch",
                                color="warning", className="me-1 fw-normal", pill=True))

    body = [
        html.Div(
            [
                badge,
                html.A(name, href=f"/facility/{facility_pk}",
                       className="ms-2 fw-semibold", target="_blank"),
                html.Span(f" · {ftype}" if ftype else "", className="text-muted ms-1"),
                html.Span(f" · {' · '.join(location_bits)}" if location_bits else "",
                          className="text-muted ms-1"),
            ],
            className="d-flex align-items-center flex-wrap mb-1",
        ),
        metrics_row,
        html.Div(
            [
                html.Em(f"…{snippet}…", className="text-dark") if snippet else
                html.Em("(no matching span found in claim text)", className="text-muted"),
            ],
            className="my-2 small",
        ),
        html.Div(
            [
                html.I(className="fas fa-phone me-1 text-muted"),
                html.Span(phone, className="me-3 small"),
                html.I(className="fas fa-map-pin me-1 text-muted"),
                html.Span(addr or "—", className="me-3 small"),
            ],
            className="mb-1",
        ),
        html.Div(
            [
                html.Small(
                    f"Sources: {int(n_sources)} across {int(n_domains)} domains",
                    className="text-muted",
                ),
                html.Span(extras, className="ms-2"),
            ],
            className="mb-2",
        ),
        html.Div(
            [
                dbc.ButtonGroup(
                    [
                        dbc.Button(
                            [html.I(className="fas fa-star me-1"), "Shortlist"],
                            id={"type": "referral-action", "action": "shortlist", "pk": facility_pk, "i": idx},
                            color="success", outline=True, size="sm",
                        ),
                        dbc.Button(
                            [html.I(className="fas fa-paper-plane me-1"), "Referred here"],
                            id={"type": "referral-action", "action": "referred", "pk": facility_pk, "i": idx},
                            color="primary", outline=True, size="sm",
                        ),
                        dbc.Button(
                            [html.I(className="fas fa-flag me-1"), "Flag"],
                            id={"type": "referral-action", "action": "flag", "pk": facility_pk, "i": idx},
                            color="danger", outline=True, size="sm",
                        ),
                    ],
                ),
                html.Span(
                    id={"type": "referral-action-feedback", "i": idx},
                    className="ms-2 small",
                ),
            ],
            className="d-flex align-items-center",
        ),
    ]
    return dbc.Card(dbc.CardBody(body), className="mb-2 shadow-sm")


def _strip_alert(strip_text: str, ranked: list[dict]):
    color = "info"
    if strip_text.startswith("⚠"):
        color = "warning"
    elif ranked and any((r.get("band") or "").lower() == "green" for r in ranked):
        color = "success"
    return dbc.Alert(strip_text, color=color, className="mb-3 py-2 small")


@callback(
    Output("referral-output", "children"),
    Output("referral-results-store", "data"),
    Input("referral-search-btn", "n_clicks"),
    State("referral-query", "value"),
    State("referral-state", "value"),
    State("referral-origin-mode", "value"),
    State("referral-from-facility", "data"),
    State("referral-pincode", "value"),
    prevent_initial_call=True,
)
def _run_search(_n, query_text, state, mode, from_pk, pincode):
    if not (query_text or "").strip() or not state:
        return dbc.Alert(
            "Type a clinical need and pick a state, then hit Search.",
            color="info", className="mb-2",
        ), no_update

    from_facility_pk = from_pk if mode == "facility" else None
    from_pincode = pincode if mode == "pincode" else None

    try:
        out = agents.referral_query(
            query_text,
            state,
            from_facility_pk=from_facility_pk,
            from_pincode=from_pincode,
            limit=10,
        )
    except Exception as exc:
        print(f"[referral] search failed: {exc}")
        return dbc.Alert(
            [
                html.I(className="fas fa-exclamation-triangle me-2"),
                html.Strong("Search failed. "),
                f"{exc}",
            ],
            color="danger",
        ), no_update

    ranked = out.get("results") or []
    strip = out.get("strip") or ""
    cards = [_result_card(i, r) for i, r in enumerate(ranked)]

    children = [_strip_alert(strip, ranked)]
    if cards:
        children.extend(cards)
    else:
        children.append(
            html.Div(
                "No facilities to display. Try a broader query or a different state.",
                className="text-muted text-center my-4",
            )
        )

    store = {"query": query_text, "n_results": len(ranked)}
    return children, store


# ──────────────────────────────────────────────────────────────────────────────
# Per-card action persistence (Shortlist / Referred / Flag → user_reviews)
# Output is one feedback span per card; we map the triggered button's `i`
# to that span's position in the ALL list.
# ──────────────────────────────────────────────────────────────────────────────

@callback(
    Output({"type": "referral-action-feedback", "i": ALL}, "children"),
    Input({"type": "referral-action", "action": ALL, "pk": ALL, "i": ALL}, "n_clicks"),
    State("referral-results-store", "data"),
    prevent_initial_call=True,
)
def _record_action(_n_clicks_list, store):
    n_cards = len(ctx.outputs_list)
    no_op = [no_update] * n_cards

    triggered = ctx.triggered_id
    if not triggered or not isinstance(triggered, dict):
        return no_op

    fired = ctx.triggered[0] if ctx.triggered else None
    if not fired or not fired.get("value"):
        return no_op

    facility_pk = triggered.get("pk")
    action = triggered.get("action")
    idx = triggered.get("i")
    if not facility_pk or not action or idx is None:
        return no_op

    value = (store or {}).get("query") or ""
    try:
        write_review(facility_pk, current_user(), action, value)
        msg = {
            "shortlist": "✓ Shortlisted",
            "referred":  "✓ Recorded as referred",
            "flag":      "✓ Flagged",
        }.get(action, "✓ Saved")
        feedback = html.Span(msg, className="text-success")
    except Exception as exc:
        print(f"[referral] write_review failed: {exc}")
        feedback = html.Span(f"⚠ Save failed: {exc}", className="text-danger")

    out = list(no_op)
    for i, item in enumerate(ctx.outputs_list):
        if item.get("id", {}).get("i") == idx:
            out[i] = feedback
            break
    return out
