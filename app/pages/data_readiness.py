"""Track 4 — Data Readiness Desk.

This page is being redesigned to consume the new data_quality_report
schema (column-level audit with consistency_issues + recommendation),
plus a Genie embed for ad-hoc exploration. Stubbed until the redesign
lands.
"""
import dash_bootstrap_components as dbc
from dash import html


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-database me-2"), "Data Readiness Desk"],
                className="mb-1",
            ),
            dbc.Alert(
                [
                    html.I(className="fas fa-tools me-2"),
                    html.Strong("Coming soon. "),
                    "Track 4 (data quality audit + Genie exploration) is being "
                    "redesigned against the new gold-design.md contract. ",
                    "Use ",
                    html.A("Find Facilities", href="/", className="alert-link"),
                    " or ",
                    html.A("Medical Desert Analysis", href="/desert", className="alert-link"),
                    " in the meantime.",
                ],
                color="info",
                className="mt-3",
            ),
        ],
        fluid=True,
    )
