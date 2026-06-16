import os
from dash import html


def render():
    space_id = os.getenv("GENIE_SPACE_ID", "")
    if not space_id:
        return html.Div(
            html.Em("Genie Space not configured (set GENIE_SPACE_ID env var)"),
            className="text-muted p-3",
        )
    workspace_url = os.getenv(
        "DATABRICKS_HOST", "https://dbc-728fcaa0-4c43.cloud.databricks.com"
    )
    iframe_url = f"{workspace_url}/explore/genie/{space_id}"
    return html.Iframe(
        src=iframe_url,
        style={"width": "100%", "height": "500px", "border": "1px solid #dee2e6", "borderRadius": "8px"},
    )
