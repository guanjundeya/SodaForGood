import dash_bootstrap_components as dbc
from dash import html
from components.uncertainty_badge import make_badge


def _coerce_list(value):
    """Silver returns ARRAY<STRING> as a Python list; coerce edge cases."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(s).strip() for s in value if s and str(s).strip()]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return []


def _evidence_section(title, value):
    items = _coerce_list(value)
    if title == "Description" and isinstance(value, str) and value.strip():
        items = [value.strip()]
    if not items:
        return dbc.AccordionItem(
            html.Em("Not available", className="text-muted"),
            title=f"{title} (no data)",
        )
    content = html.Ul(
        [html.Li(item, style={"fontSize": "0.85rem"}) for item in items[:20]],
        className="mb-0",
    )
    return dbc.AccordionItem(content, title=f"{title} ({len(items)} claims)")


def render(facility, trust=None):
    name = facility.get("name") or "Unknown Facility"
    score = trust.get("overall_score") if trust else None
    n_sources = trust.get("n_sources", 0) if trust else 0
    n_fields = trust.get("n_fields_populated_key", 0) if trust else 0
    geo_conf = facility.get("geo_confidence", "unknown")
    evidence = trust.get("evidence_summary", "") if trust else ""

    header = dbc.CardHeader(
        [
            html.Div(
                [
                    html.H4(name, className="mb-0 d-inline"),
                    html.Span(
                        make_badge(score, n_sources, geo_conf, n_fields),
                        className="ms-2",
                    ),
                ],
                className="d-flex align-items-center",
            ),
            html.Small(
                f"{facility.get('address_city', '')} | "
                f"{facility.get('address_stateOrRegion', '')} | "
                f"PIN: {facility.get('address_zipOrPostcode', '')}",
                className="text-muted",
            ),
        ]
    )

    meta_items = []
    year = facility.get("year_established") or facility.get("yearEstablished")
    if year not in (None, "null", "", "0", 0):
        meta_items.append(f"Est. {year}")
    docs = facility.get("number_doctors") or facility.get("numberDoctors")
    if docs not in (None, "null", "0", "", 0):
        meta_items.append(f"Doctors: {docs}")
    if facility.get("capacity") not in (None, "null", "0", ""):
        meta_items.append(f"Capacity: {facility['capacity']}")

    body = dbc.CardBody(
        [
            html.Div(
                [dbc.Badge(m, color="light", text_color="dark", className="me-1") for m in meta_items],
                className="mb-2",
            ) if meta_items else html.Div(),
            html.P(
                [html.Strong("Evidence: "), evidence or "Not yet computed."],
                className="small mb-2",
            ),
            html.Hr(),
            html.H6("Raw Source Data (cited fields)", className="text-muted mb-2"),
            dbc.Accordion(
                [
                    _evidence_section("Capability", facility.get("capability_clean")),
                    _evidence_section("Procedures", facility.get("procedure_clean")),
                    _evidence_section("Equipment", facility.get("equipment_clean")),
                    _evidence_section("Description", facility.get("description")),
                ],
                start_collapsed=False,
                always_open=True,
            ),
        ]
    )

    footer = dbc.CardFooter(
        dbc.ButtonGroup(
            [
                dbc.Button(
                    [html.I(className="fas fa-sticky-note me-1"), "Note"],
                    color="outline-primary",
                    size="sm",
                    id={"type": "btn-action", "action": "note"},
                ),
                dbc.Button(
                    [html.I(className="fas fa-star me-1"), "Shortlist"],
                    color="outline-success",
                    size="sm",
                    id={"type": "btn-action", "action": "shortlist"},
                ),
                dbc.Button(
                    [html.I(className="fas fa-flag me-1"), "Flag"],
                    color="outline-danger",
                    size="sm",
                    id={"type": "btn-action", "action": "flag"},
                ),
                dbc.Button(
                    [html.I(className="fas fa-edit me-1"), "Override Score"],
                    color="outline-warning",
                    size="sm",
                    id={"type": "btn-action", "action": "override"},
                ),
            ]
        )
    )

    return dbc.Card([header, body, footer], className="shadow-sm")
