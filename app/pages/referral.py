"""Track 3 — Referral Copilot.

This page is being redesigned to consume the new gold contract
(facility_pk, band, specialty_tags, source_links_clean) and to call
the MAS supervisor's referral_agent. Stubbed until the redesign lands.
"""
import dash_bootstrap_components as dbc
from dash import html


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-microscope me-2"), "Referral Copilot"],
                className="mb-1",
            ),
            dbc.Alert(
                [
                    html.I(className="fas fa-tools me-2"),
                    html.Strong("Coming soon. "),
                    "Track 3 (semantic referral search) is being redesigned against "
                    "the new gold-design.md contract and the MAS supervisor. ",
                    "Use ",
                    html.A("Find Facilities", href="/", className="alert-link"),
                    " or ",
                    html.A("Map View", href="/map", className="alert-link"),
                    " in the meantime.",
                ],
                color="info",
                className="mt-3",
            ),
        ],
        fluid=True,
    )
