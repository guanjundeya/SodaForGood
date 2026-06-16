"""Track 3 referral runtime — calls Vector Search, ranks, builds the honesty strip.

Single public entry point: `referral_query(query_text, state, ...)`. The page in
`app/pages/referral.py` calls it once per Search-button click and renders the
result dict directly. T1, T2, T4 do not import this module — they read silver/gold
via `app/db.py`.

Spec: `docs/track3-plan.md §3` (composite ranking) and `§8` (runtime sketch).
"""
from __future__ import annotations

import math
import os
import re
import threading
from functools import lru_cache
from typing import Any

import db


VS_ENDPOINT_NAME = os.getenv("VS_ENDPOINT_NAME", "facilitylens-vs-endpoint")
VS_INDEX_NAME = os.getenv(
    "VS_INDEX_NAME", "workspace.facilitylens_gold.facilitylens_facility_index"
)

# Columns we ask VS to return on every query (everything the result card or
# composite ranker needs). Order matters — VS returns a 2D array zipped with
# this list plus a trailing similarity score.
VS_COLUMNS = [
    "facility_pk", "unique_id", "name",
    "facilityTypeId", "operatorTypeId",
    "address_city", "address_line1",
    "nfhs_state", "nfhs_district", "geo_confidence",
    "primary_phone", "specialty_tags",
    "latitude", "longitude",
    "overall_score", "band",
    "n_sources", "n_distinct_domains",
    "has_authoritative_source", "consistency_flag",
    "embedding_text",
]

# Composite-rank knobs. Documented in track3-plan.md §3.
W_TRUST = 0.40
W_MATCH = 0.40
W_PROXIMITY = 0.20
RED_PENALTY = 30.0
CONSISTENCY_PENALTY = 15.0
PROXIMITY_DECAY_KM = 50.0
SNIPPET_RADIUS_CHARS = 50
OVER_FETCH_MULTIPLIER = 3   # we fetch 3× the user-visible limit, drop bad coords, then trim

_lock = threading.Lock()
_pincode_centroids: dict[str, dict[str, float]] | None = None


# ──────────────────────────────────────────────────────────────────────────────
# VS client (lazy + auth via WorkspaceClient)
# ──────────────────────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _vs_index():
    """Return a cached `databricks.vector_search.client.VectorSearchClient` index handle."""
    from databricks.sdk import WorkspaceClient
    from databricks.vector_search.client import VectorSearchClient

    w = WorkspaceClient()
    headers = w.config.authenticate()
    auth = headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    if not token:
        raise RuntimeError("could not resolve workspace auth token")
    vsc = VectorSearchClient(
        workspace_url=w.config.host,
        personal_access_token=token,
        disable_notice=True,
    )
    return vsc.get_index(endpoint_name=VS_ENDPOINT_NAME, index_name=VS_INDEX_NAME)


# ──────────────────────────────────────────────────────────────────────────────
# Pincode centroid cache (loaded once at first call; refreshed on app reload)
# ──────────────────────────────────────────────────────────────────────────────

def _load_pincode_centroids() -> dict[str, dict[str, float]]:
    global _pincode_centroids
    with _lock:
        if _pincode_centroids is not None:
            return _pincode_centroids
        rows = db.query(
            "SELECT pincode, lat, lon FROM workspace.facilitylens_silver.pincode_centroid"
        )
        _pincode_centroids = {
            r["pincode"]: {"lat": float(r["lat"]), "lon": float(r["lon"])}
            for r in rows
            if r.get("pincode") and r.get("lat") is not None and r.get("lon") is not None
        }
    return _pincode_centroids


def _origin_from_facility(facility_pk: str) -> dict | None:
    """Resolve an origin (lat, lon, label) from a facility_pk."""
    rows = db.query(
        "SELECT name, latitude, longitude, is_in_india_bounds "
        "FROM facilities_enriched WHERE facility_pk = %s LIMIT 1",
        (facility_pk,),
    )
    if not rows:
        return None
    r = rows[0]
    if not r.get("is_in_india_bounds") or r.get("latitude") is None or r.get("longitude") is None:
        return {"kind": "facility_no_coords", "label": r.get("name") or facility_pk}
    return {
        "kind": "facility",
        "lat": float(r["latitude"]),
        "lon": float(r["longitude"]),
        "label": r.get("name") or facility_pk,
    }


def _origin_from_pincode(pincode: str) -> dict | None:
    p = (pincode or "").strip()
    if not p:
        return None
    centroids = _load_pincode_centroids()
    hit = centroids.get(p)
    if not hit:
        return {"kind": "pincode_unmatched", "pincode": p}
    return {"kind": "pincode", "lat": hit["lat"], "lon": hit["lon"], "label": f"Pincode {p}"}


def _resolve_origin(
    from_facility_pk: str | None,
    from_pincode: str | None,
    state: str,
) -> dict:
    """Return one of: facility / pincode / pincode_unmatched / facility_no_coords / state_only.

    The state_only branch is also taken when neither input was provided.
    """
    if from_facility_pk:
        origin = _origin_from_facility(from_facility_pk)
        if origin:
            return origin
    if from_pincode:
        origin = _origin_from_pincode(from_pincode)
        if origin:
            return origin
    return {"kind": "state_only", "label": state.title() if state else ""}


# ──────────────────────────────────────────────────────────────────────────────
# Geometry + composite ranking
# ──────────────────────────────────────────────────────────────────────────────

_EARTH_RADIUS_KM = 6371.0088


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _proximity_signal(distance_km: float | None, origin_kind: str) -> float:
    """0–100 proximity component. Continuous in flows A/B, binary in flow C."""
    if origin_kind in ("state_only", "pincode_unmatched", "facility_no_coords"):
        return 100.0  # in-state already filtered upstream; no further signal
    if distance_km is None:
        return 0.0
    return 100.0 * math.exp(-distance_km / PROXIMITY_DECAY_KM)


def _rank(
    raw_rows: list[dict],
    origin: dict,
) -> list[dict]:
    """Drop bad coords, attach distance + composite score, sort descending."""
    use_distance = origin.get("kind") in ("facility", "pincode")
    ranked = []
    for r in raw_rows:
        lat, lon = r.get("latitude"), r.get("longitude")
        in_bounds = (
            lat is not None and lon is not None
            and 8.0 <= lat <= 37.0 and 68.0 <= lon <= 97.0
        )
        if use_distance and not in_bounds:
            # haversine ranking only makes sense for in-India facilities
            continue
        distance_km = (
            _haversine_km(origin["lat"], origin["lon"], lat, lon)
            if use_distance and in_bounds else None
        )

        trust_signal = float(r.get("overall_score") or 0)
        match_signal = float(r.get("score") or 0) * 100
        proximity = _proximity_signal(distance_km, origin.get("kind", "state_only"))

        score = (
            W_TRUST * trust_signal
            + W_MATCH * match_signal
            + W_PROXIMITY * proximity
        )
        if (r.get("band") or "").lower() == "red":
            score -= RED_PENALTY
        if r.get("consistency_flag"):
            score -= CONSISTENCY_PENALTY

        r2 = dict(r)
        r2["distance_km"] = distance_km
        r2["composite_score"] = round(score, 2)
        r2["trust_signal"] = round(trust_signal, 1)
        r2["match_signal"] = round(match_signal, 1)
        r2["proximity_signal"] = round(proximity, 1)
        ranked.append(r2)

    ranked.sort(key=lambda x: x["composite_score"], reverse=True)
    return ranked


# ──────────────────────────────────────────────────────────────────────────────
# Snippet extraction (deterministic, ±50 chars)
# ──────────────────────────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _query_terms(query_text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall((query_text or "").lower()) if len(t) >= 3]


def _extract_snippet(text: str, query_text: str, radius: int = SNIPPET_RADIUS_CHARS) -> str:
    """±radius chars around the first matched query term in `text`. Empty string if no match."""
    if not text:
        return ""
    terms = _query_terms(query_text)
    if not terms:
        return text[: radius * 2].rstrip() + ("…" if len(text) > radius * 2 else "")
    text_lc = text.lower()
    earliest = None
    for term in terms:
        i = text_lc.find(term)
        if i >= 0 and (earliest is None or i < earliest):
            earliest = i
    if earliest is None:
        return ""
    start = max(0, earliest - radius)
    end = min(len(text), earliest + radius)
    snippet = text[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(text):
        snippet = snippet + "…"
    return snippet


# ──────────────────────────────────────────────────────────────────────────────
# Honesty strip (templated, drift-free)
# ──────────────────────────────────────────────────────────────────────────────

def _build_strip(
    ranked: list[dict],
    state: str,
    origin: dict,
    query_text: str,
    total_raw: int,
    limit: int,
) -> str:
    state_disp = (state or "").title() if state else "(unspecified)"

    # Pincode unrecognized — flow degraded to state-only.
    if origin.get("kind") == "pincode_unmatched":
        prefix = (
            f"ℹ Pincode {origin.get('pincode')} not in our coverage — "
            "using state-level search. Distance ranking disabled. "
        )
    elif origin.get("kind") == "facility_no_coords":
        prefix = (
            f"ℹ Origin facility {origin.get('label')!r} has no coordinates — "
            "using state-level search. Distance ranking disabled. "
        )
    else:
        prefix = ""

    if not ranked:
        if total_raw == 0:
            return prefix + (
                f"⚠ No facility's claim text matches \"{query_text}\" in {state_disp}. "
                "Try a broader term or remove the state filter."
            )
        return prefix + (
            f"⚠ Found {total_raw} matches in {state_disp} but none have valid coordinates "
            "to rank by distance. Try state-only search."
        )

    g = sum(1 for r in ranked if (r.get("band") or "").lower() == "green")
    a = sum(1 for r in ranked if (r.get("band") or "").lower() == "amber")
    rb = sum(1 for r in ranked if (r.get("band") or "").lower() == "red")

    n_shown = min(limit, len(ranked))

    use_distance = origin.get("kind") in ("facility", "pincode")
    distances = [r["distance_km"] for r in ranked[:n_shown] if r.get("distance_km") is not None]
    closest = min(distances) if distances else None
    farthest = max(distances) if distances else None

    origin_label = origin.get("label") or state_disp

    # No-Green case
    if g == 0 and (a + rb) > 0:
        msg = (
            f"⚠ No Green-band facility in {state_disp} matches \"{query_text}\". "
            f"Showing {a} Amber + {rb} Red — verify by phone before referring."
        )
        if use_distance and closest is not None:
            msg += f" Closest: {closest:.0f} km."
        return prefix + msg

    # All matches very far in flows A/B
    if use_distance and closest is not None and closest > 500:
        return prefix + (
            f"ℹ Closest matching facility is {closest:.0f} km away in {state_disp}. "
            "Expand to neighboring states?"
        )

    # Healthy banner
    parts = [f"Top {n_shown} of {total_raw} in {state_disp}.",
             f"{g} Green · {a} Amber · {rb} Red."]
    if use_distance and closest is not None and farthest is not None:
        parts.append(f"Closest: {closest:.0f} km · Farthest shown: {farthest:.0f} km.")
    parts.append(f"Origin: {origin_label}.")
    return prefix + " ".join(parts)


# ──────────────────────────────────────────────────────────────────────────────
# Vector Search call + result-dict shaping
# ──────────────────────────────────────────────────────────────────────────────

def _vs_search(query_text: str, state: str, num_results: int) -> list[dict]:
    """Run the VS hybrid query with the state pre-filter; return list of dicts."""
    idx = _vs_index()
    raw = idx.similarity_search(
        query_text=query_text,
        columns=VS_COLUMNS,
        num_results=num_results,
        query_type="HYBRID",
        filters={"nfhs_state": (state or "").upper()} if state else None,
    )
    if not isinstance(raw, dict):
        return []
    rows = raw.get("result", {}).get("data_array", []) or []
    cols_with_score = VS_COLUMNS + ["score"]
    return [dict(zip(cols_with_score, r)) for r in rows]


# ──────────────────────────────────────────────────────────────────────────────
# Public entry point
# ──────────────────────────────────────────────────────────────────────────────

def referral_query(
    query_text: str,
    state: str,
    *,
    from_facility_pk: str | None = None,
    from_pincode: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Run the Track 3 search.

    Returns:
        {
            "strip":   <honesty-strip text>,
            "results": [<top-K result dicts, each with composite_score, snippet, …>],
            "origin":  <origin dict for UI labels>,
            "state":   <state filter actually used>,
            "query":   <query text>,
        }
    """
    state = (state or "").strip().upper()
    query_text = (query_text or "").strip()

    origin = _resolve_origin(from_facility_pk, from_pincode, state)

    if not query_text or not state:
        return {
            "strip": "Enter a clinical need and pick a state to search.",
            "results": [],
            "origin": origin,
            "state": state,
            "query": query_text,
        }

    fetch_n = max(limit * OVER_FETCH_MULTIPLIER, 30)
    raw = _vs_search(query_text, state, fetch_n)

    ranked = _rank(raw, origin)
    for r in ranked:
        r["snippet"] = _extract_snippet(r.get("embedding_text") or "", query_text)

    strip = _build_strip(ranked, state, origin, query_text, total_raw=len(raw), limit=limit)
    return {
        "strip": strip,
        "results": ranked[:limit],
        "origin": origin,
        "state": state,
        "query": query_text,
    }
