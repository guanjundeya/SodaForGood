import dash_bootstrap_components as dbc
from dash import html


def _to_num(val, default=0):
    if val is None or val == "" or val == "None":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def make_badge(score, n_sources=0, geo_confidence="matched", n_fields=0):
    score = _to_num(score, None)
    n_sources = int(_to_num(n_sources, 0))
    n_fields = int(_to_num(n_fields, 0))

    if score is None:
        return dbc.Badge("No Data", className="badge-soft-secondary me-1")

    if score >= 70 and n_sources >= 2 and geo_confidence == "matched":
        badge_class = "badge-soft-success"
        label = "High Confidence"
    elif score < 40 or n_sources == 0 or geo_confidence == "unmatched":
        badge_class = "badge-soft-danger"
        label = "Low Confidence"
    else:
        badge_class = "badge-soft-warning"
        label = "Medium"

    display_score = int(score)
    badge_id = f"badge-{abs(hash((display_score, n_sources, geo_confidence))) % 999999}"
    tooltip_text = (
        f"Data Confidence: {display_score}/100 | "
        f"{n_fields}/5 fields | "
        f"{n_sources} sources | "
        f"Geo: {geo_confidence}"
    )

    return html.Span(
        [
            dbc.Badge(
                f"{label} ({display_score})",
                pill=True,
                id=badge_id,
                className=f"{badge_class} me-1",
            ),
            dbc.Tooltip(tooltip_text, target=badge_id, placement="top"),
        ]
    )


def score_color(score):
    score = _to_num(score, None)
    if score is None:
        return "secondary"
    if score >= 70:
        return "success"
    if score >= 40:
        return "warning"
    return "danger"
