"""Facility detail card — implements the 6-section layout from track1-plan §2.2.

Sections, top to bottom:
  1. Header strip (name, type chip, city/state, badge + numeric score)
  2. "Why this score" accordion (5 component bars)
  3. Consistency warning banner (only when consistency_flag = TRUE)
  4. Description (with boilerplate fallback)
  5. Claim accordions (Capability, Procedure, Equipment) — empty sections hidden
  6. Sources table (URL, domain, type, ✓ for authoritative, "directory" for aggregators)
  7. Activity section (collapsed user_reviews; hidden if empty)
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

import dash_bootstrap_components as dbc
from dash import html

from components.uncertainty_badge import make_badge


# --- Helpers -----------------------------------------------------------------

def _coerce_list(value):
    """Silver returns ARRAY<STRING> as a Python list; coerce edge cases."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(s).strip() for s in value if s and str(s).strip()]
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return []
        # Sometimes serializes to "[..]" JSON
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if x and str(x).strip()]
            except (ValueError, TypeError):
                pass
        return [s]
    return []


_BOILERPLATE_DESCRIPTIONS = {
    "hospital", "clinic", "dentist", "n/a", "na", "none", "null", "-",
}


def _is_boilerplate_description(text):
    if not text:
        return True
    s = str(text).strip().lower()
    if not s:
        return True
    if s in _BOILERPLATE_DESCRIPTIONS:
        return True
    if len(s) < 25:
        return True
    return False


_AUTHORITATIVE_DOMAINS = re.compile(
    r"(\.gov\.in$|\.nic\.in$|^pubmed\.|ncbi\.nlm\.nih\.gov$|^pmc\.ncbi\.nlm\.nih\.gov$|wikipedia\.org$)"
)
_AGGREGATOR_DOMAINS = {
    "practo.com", "facebook.com", "justdial.com", "sulekha.com",
    "indiamart.com", "lybrate.com", "skedoc.com", "medindia.net",
    "zoominfo.com", "scribd.com", "policyx.com", "sehat.com",
}


def _classify_domain(domain):
    if not domain:
        return None
    d = domain.lower().lstrip("www.")
    if _AUTHORITATIVE_DOMAINS.search(d):
        return "authoritative"
    if d in _AGGREGATOR_DOMAINS:
        return "aggregator"
    # Sub-aggregator suffix matching
    if any(d.endswith("." + a) or d == a for a in _AGGREGATOR_DOMAINS):
        return "aggregator"
    return None


def _parse_source_links(raw):
    """Returns a list of {url, domain, type} dicts from source_links_clean."""
    if raw is None:
        return []
    items = raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        try:
            items = json.loads(s)
        except (ValueError, TypeError):
            return []
    if not isinstance(items, list):
        return []
    out = []
    for el in items:
        if not isinstance(el, dict):
            continue
        url = el.get("0") or el.get("url")
        kind = el.get("1") or el.get("type") or ""
        if not url:
            continue
        try:
            domain = urlparse(url).netloc.lower()
        except Exception:
            domain = ""
        out.append({"url": str(url), "domain": domain, "type": str(kind).strip()})
    return out


# --- Section renderers -------------------------------------------------------

_TYPE_LABEL = {"hospital": "Hospital", "clinic": "Clinic", "dentist": "Dentist"}
_BAND_COLOR = {"Green": "success", "Amber": "warning", "Red": "danger"}


def _header(facility, trust):
    name = facility.get("name") or "Unknown Facility"
    ftype = (facility.get("facilityTypeId") or "").lower()
    type_chip = (
        dbc.Badge(_TYPE_LABEL.get(ftype, ftype.title()),
                  color="light", text_color="dark", className="ms-2")
        if ftype and ftype != "null" else None
    )

    band = trust.get("band") if trust else None
    score = trust.get("overall_score") if trust else None

    score_pill = None
    if band and score is not None:
        try:
            score_int = int(round(float(score)))
        except (TypeError, ValueError):
            score_int = None
        if score_int is not None:
            score_pill = dbc.Badge(
                f"{band} · {score_int}/100",
                color=_BAND_COLOR.get(band, "secondary"),
                className="ms-2 fs-6",
            )

    location = " · ".join(
        [v for v in (facility.get("address_city"), facility.get("address_stateOrRegion"))
         if v and str(v).strip() and str(v) != "null"]
    )

    return dbc.CardHeader(
        [
            html.Div(
                [
                    html.H4(name, className="mb-0 d-inline-block"),
                    type_chip if type_chip else None,
                    score_pill if score_pill else None,
                ],
                className="d-flex align-items-center flex-wrap",
            ),
            html.Small(location, className="text-muted") if location else None,
        ]
    )


def _why_score(trust):
    if not trust or trust.get("overall_score") is None:
        return None

    components = [
        ("Domain diversity (40%)",     trust.get("domain_diversity_score", 0)),
        ("Completeness (25%)",         trust.get("completeness_score", 0)),
        ("Text specificity (20%)",     trust.get("text_specificity_score", 0)),
        ("Digital activity (10%)",     trust.get("digital_activity_score", 0)),
        ("Authoritative source (5%)",  trust.get("authoritative_source_bonus", 0)),
    ]

    bars = []
    for label, val in components:
        try:
            pct = max(0, min(100, int(round(float(val or 0) * 100))))
        except (TypeError, ValueError):
            pct = 0
        bars.append(
            dbc.Row(
                [
                    dbc.Col(html.Small(label), md=4),
                    dbc.Col(dbc.Progress(value=pct, max=100, className="mb-1"), md=7),
                    dbc.Col(html.Small(f"{pct}%"), md=1),
                ],
                className="mb-1 align-items-center",
            )
        )

    n_sources = trust.get("n_sources") or 0
    n_domains = trust.get("n_distinct_domains") or 0
    n_fields  = trust.get("n_fields_populated_key") or 0
    auth_phrase = (
        "gov/academic source present"
        if (trust.get("authoritative_source_bonus") and float(trust["authoritative_source_bonus"]) > 0)
        else "no gov/academic source"
    )
    summary_line = (
        f"{int(n_sources)} sources from {int(n_domains)} distinct domains · "
        f"{int(n_fields)}/5 key fields populated · {auth_phrase}."
    )

    return dbc.Accordion(
        dbc.AccordionItem(
            [
                html.Div(bars),
                html.Hr(className="my-2"),
                html.Small(summary_line, className="text-muted"),
            ],
            title="Why this score",
        ),
        start_collapsed=True,
        className="mb-3",
    )


def _consistency_banner(facility, trust):
    if not trust or not trust.get("consistency_flag"):
        return None
    capacity = facility.get("capacity")
    docs = facility.get("numberDoctors")
    detail = ""
    if capacity and docs and str(capacity) not in ("null", "0", "") and str(docs) not in ("null", "0", ""):
        detail = (
            f"This facility reports a capacity of {capacity} beds with {docs} doctor"
            f"{'' if str(docs) == '1' else 's'}. "
        )
    return dbc.Alert(
        [
            html.I(className="fas fa-exclamation-triangle me-2"),
            html.Strong("Internal contradiction detected. "),
            detail,
            "The doctor count is likely a pipeline default, not the real value. "
            "We've subtracted 20 points from this facility's trust score.",
        ],
        color="warning",
        className="mb-3",
    )


def _description(facility):
    desc = (facility.get("description") or "").strip()
    if _is_boilerplate_description(desc):
        return html.P(
            html.Em("No descriptive summary in source data.", className="text-muted"),
            className="mb-3",
        )
    return html.P(desc, className="mb-3")


def _claim_accordion(facility):
    sections = [
        ("Capability", facility.get("capability_clean")),
        ("Procedure",  facility.get("procedure_clean")),
        ("Equipment",  facility.get("equipment_clean")),
    ]
    items = []
    for title, raw in sections:
        elements = _coerce_list(raw)
        if not elements:
            continue
        items.append(
            dbc.AccordionItem(
                html.Ul(
                    [html.Li(e, style={"fontSize": "0.875rem"}) for e in elements[:50]],
                    className="mb-0",
                ),
                title=f"{title} ({len(elements)} claim{'s' if len(elements) != 1 else ''})",
            )
        )
    if not items:
        return None
    return dbc.Accordion(items, start_collapsed=True, className="mb-3", always_open=True)


def _domain_chip(classification):
    if classification == "authoritative":
        return html.Span(
            html.I(className="fas fa-check-circle text-success me-1"),
            title="Authoritative source (gov / pubmed / wikipedia)",
        )
    if classification == "aggregator":
        return dbc.Badge("directory", color="light", text_color="muted",
                         className="ms-1 fw-normal")
    return None


def _sources_section(facility, trust):
    links = _parse_source_links(facility.get("source_links_clean"))
    n_sources = trust.get("n_sources") if trust else len(links)
    n_domains = trust.get("n_distinct_domains") if trust else len({l["domain"] for l in links if l["domain"]})

    header = html.Div(
        [
            html.H6("Sources", className="mb-1"),
            html.Small(
                [
                    "This record was synthesized from ",
                    html.Strong(f"{int(n_sources or 0)} sources"),
                    " across ",
                    html.Strong(f"{int(n_domains or 0)} distinct domains"),
                    ". The FDR pipeline does not record which source backs which "
                    "individual claim, so we list all sources at the facility "
                    "level — verifying any specific claim means following the URLs.",
                ],
                className="text-muted",
            ),
        ],
        className="mb-2",
    )

    if not links:
        return html.Div([header, html.Em("No source URLs available.", className="text-muted")])

    rows = []
    for i, link in enumerate(links, 1):
        cls = _classify_domain(link["domain"])
        chip = _domain_chip(cls)
        rows.append(
            html.Tr(
                [
                    html.Td(str(i), style={"width": "40px"}),
                    html.Td(
                        html.A(
                            link["url"][:90] + ("…" if len(link["url"]) > 90 else ""),
                            href=link["url"],
                            target="_blank",
                            rel="noopener noreferrer",
                            className="small",
                        )
                    ),
                    html.Td(html.Small(link["domain"] or "—", className="text-muted")),
                    html.Td(html.Small(link["type"] or "—", className="text-muted")),
                    html.Td(chip if chip else ""),
                ]
            )
        )

    table = dbc.Table(
        [
            html.Thead(
                html.Tr(
                    [
                        html.Th("#"),
                        html.Th("URL"),
                        html.Th("Domain"),
                        html.Th("Type"),
                        html.Th(""),
                    ]
                )
            ),
            html.Tbody(rows),
        ],
        size="sm",
        hover=True,
        responsive=True,
        className="mb-0",
    )

    return html.Div(
        [
            header,
            dbc.Accordion(
                dbc.AccordionItem(
                    table,
                    title=f"Show all {len(links)} source URLs",
                ),
                start_collapsed=True,
                className="mb-3",
            ),
        ]
    )


def _activity_section(activity):
    if not activity:
        return None
    items = []
    for r in activity:
        ts = r.get("created_at")
        ts_str = str(ts)[:10] if ts else ""
        action = r.get("action", "")
        user = r.get("user_id", "anon").split("@")[0]
        value = (r.get("value") or "").strip()
        line = f"{user} {action}"
        if action == "note" and value:
            line += f": “{value[:120]}”"
        if ts_str:
            line += f"  ({ts_str})"
        items.append(html.Li(html.Small(line)))
    return dbc.Accordion(
        dbc.AccordionItem(
            html.Ul(items, className="mb-0"),
            title=f"Activity ({len(activity)} entr{'ies' if len(activity) != 1 else 'y'})",
        ),
        start_collapsed=True,
        className="mb-3",
    )


# --- Public render -----------------------------------------------------------

def render(facility, trust=None, activity=None):
    """Render the full 6-section facility detail card."""
    trust = trust or {}

    # Section 1 — header
    header = _header(facility, trust)

    # Body sections (in order from track1-plan §2.2)
    body_children = []

    # Section 2 — why this score
    why = _why_score(trust)
    if why is not None:
        body_children.append(why)

    # Section 3 — consistency banner
    banner = _consistency_banner(facility, trust)
    if banner is not None:
        body_children.append(banner)

    # Section 4 — description
    body_children.append(html.H6("Description", className="mb-1"))
    body_children.append(_description(facility))

    # Section 5 — claim accordions
    claims = _claim_accordion(facility)
    if claims is not None:
        body_children.append(html.H6("Claims (raw source text)", className="mb-2"))
        body_children.append(claims)

    # Section 6 — sources
    body_children.append(_sources_section(facility, trust))

    # Section 7 — activity
    activity_section = _activity_section(activity)
    if activity_section is not None:
        body_children.append(html.H6("Activity", className="mb-2 mt-2"))
        body_children.append(activity_section)

    return dbc.Card([header, dbc.CardBody(body_children)], className="shadow-sm")


def render_compact(facility, trust=None):
    """A compact one-line representation used by the desert drill-down."""
    trust = trust or {}
    n_sources = trust.get("n_sources", 0) or 0
    n_fields = trust.get("n_fields_populated_key", 0) or 0
    geo = facility.get("geo_confidence", "matched")
    score = trust.get("overall_score")
    name = facility.get("name") or "Unknown"
    pk = facility.get("facility_pk")

    sub_bits = []
    cap = _coerce_list(facility.get("capability_clean"))
    if cap:
        sub_bits.append(", ".join(cap[:4]))
    location = " · ".join(
        [v for v in (facility.get("address_city"), facility.get("address_stateOrRegion"))
         if v and str(v).strip() and str(v) != "null"]
    )

    return dbc.ListGroupItem(
        [
            html.Div(
                [
                    make_badge(score, n_sources, geo, n_fields),
                    html.A(name, href=f"/facility/{pk}", className="ms-2 fw-semibold"),
                ],
                className="d-flex align-items-center",
            ),
            html.Small(location, className="text-muted d-block") if location else None,
            html.Small(sub_bits[0], className="text-muted d-block") if sub_bits else None,
        ]
    )
