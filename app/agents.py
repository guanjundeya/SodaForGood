"""FacilityLens AI client — talks to the deployed MAS supervisor.

The supervisor routes NL queries to one of four sub-agents (trust /
referral / desert / data_readiness). Each helper templates a prompt that
the supervisor will route deterministically and returns either the narrated
text or — if structured data is needed — the function_call_output row.
"""
import json
import os
from typing import Any

import requests

TOKEN_VARS = ("DATABRICKS_TOKEN", "MAS_TOKEN")

_ws_client = None


def _get_ws_client():
    global _ws_client
    if _ws_client is None:
        from databricks.sdk import WorkspaceClient
        _ws_client = WorkspaceClient()
    return _ws_client


def _token() -> str | None:
    for v in TOKEN_VARS:
        t = os.getenv(v)
        if t:
            return t
    try:
        w = _get_ws_client()
        headers = w.config.authenticate()
        auth = headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:]
    except Exception:
        pass
    return None


def _mas_url() -> str | None:
    return os.getenv("MAS_ENDPOINT_URL")


def _call_mas(prompt: str) -> dict[str, Any]:
    """POST a natural-language prompt; return the parsed Responses payload."""
    url, token = _mas_url(), _token()
    if not url or not token:
        print(f"[agents] MAS not configured: url={'set' if url else 'missing'}, token={'set' if token else 'missing'}")
        return {"error": "MAS not configured", "fallback": True}
    try:
        print(f"[agents] Calling MAS: {prompt[:80]}...")
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"input": [{"role": "user", "content": prompt}]},
            timeout=90,
        )
        print(f"[agents] MAS HTTP {resp.status_code}, content-length: {len(resp.content)}")
        resp.raise_for_status()
        if not resp.content:
            return {"error": "MAS returned empty response", "fallback": True}
        data = resp.json()
        print(f"[agents] MAS response keys: {list(data.keys())}")
        return data
    except requests.RequestException as exc:
        print(f"[agents] MAS call failed: {exc}")
        return {"error": str(exc), "fallback": True}


def _final_text(payload: dict) -> str:
    """Extract the supervisor's final assistant message.

    Handles three formats:
    - MLflow chat: {"choices": [{"message": {"content": "..."}}]}
    - OpenAI Responses trace: {"output": [{"type": "message", "role": "assistant", ...}]}
    - Legacy text field: {"text": "..." or {"value": "..."}}
    """
    # MLflow chat format (standard for Agent Bricks serving endpoints)
    choices = payload.get("choices")
    if choices:
        content = choices[0].get("message", {}).get("content", "")
        if content:
            return content

    # Check top-level text field (some MAS versions)
    if payload.get("text"):
        txt = payload["text"]
        if isinstance(txt, str):
            return txt
        if isinstance(txt, dict) and txt.get("value"):
            return txt["value"]

    # OpenAI Responses trace format
    for item in reversed(payload.get("output", [])):
        if item.get("type") == "message" and item.get("role") == "assistant":
            for chunk in item.get("content", []):
                if chunk.get("type") == "output_text":
                    return chunk["text"]
                if chunk.get("type") == "text":
                    return chunk.get("text", "")
    return ""


def _function_output(payload: dict, fn_name_suffix: str) -> list[dict]:
    """Pull the structured row data out of a function_call_output entry."""
    for item in payload.get("output", []):
        if item.get("type") == "function_call_output" and fn_name_suffix in item.get("name", ""):
            raw = item.get("output", "")
            try:
                data = json.loads(raw) if isinstance(raw, str) else raw
                cols, rows = data.get("columns", []), data.get("rows", [])
                return [dict(zip(cols, r)) for r in rows]
            except (json.JSONDecodeError, AttributeError):
                return []
    return []


# ---------- Public API used by app pages ----------

def trust_query(facility_id: str) -> dict:
    """Track 1 — score breakdown + raw cited text for one facility."""
    payload = _call_mas(
        f"Tell me about facility {facility_id} — give me the trust score, "
        "raw capability and procedure text, and what it claims to do."
    )
    if payload.get("fallback"):
        return payload
    rows = _function_output(payload, "fn_trust_lookup")
    return {
        "narrative": _final_text(payload),
        "row": rows[0] if rows else None,
        "raw": payload,
    }


def referral_query(query_text: str, state: str | None = None) -> dict:
    """Track 3 — top-3 trust-weighted facility matches."""
    if state:
        prompt = f"Find a facility for {query_text} in {state}"
    else:
        prompt = (
            f"Find a facility for {query_text} across all states in India. "
            "Do not ask for clarification — search all available states and return the top results."
        )
    payload = _call_mas(prompt)
    mas_failed = payload.get("fallback")

    mas_narrative = ""
    if not mas_failed:
        mas_narrative = _final_text(payload)
        results = _function_output(payload, "fn_referral_search")
        print(f"[agents] referral: narrative_len={len(mas_narrative)}, results_count={len(results)}")
        if results:
            return {"narrative": mas_narrative, "results": results, "raw": payload}
        print(f"[agents] referral: MAS returned no structured results, falling back to VS")

    # Fallback: direct Vector Search when MAS is unavailable or returns no results
    vs_results = vector_search(query_text, num_results=5, state_filter=state)
    print(f"[agents] referral: VS fallback returned {len(vs_results)} results")
    if vs_results:
        return {
            "narrative": mas_narrative,
            "results": vs_results,
            "source": "vector_search_fallback",
        }

    # Last resort: SQL keyword search when VS is also unavailable/empty
    sql_results = sql_keyword_search(query_text, num_results=5, state_filter=state)
    print(f"[agents] referral: SQL keyword fallback returned {len(sql_results)} results")
    return {
        "narrative": mas_narrative,
        "results": sql_results,
        "source": "sql_keyword_fallback",
    }


def desert_query(district: str, state: str) -> dict:
    """Track 2 — desert tier + 2-sentence narrative."""
    payload = _call_mas(f"Is {district} district in {state} a medical desert?")
    if payload.get("fallback"):
        return payload
    rows = _function_output(payload, "fn_desert_lookup")
    return {
        "narrative": _final_text(payload),
        "row": rows[0] if rows else None,
        "raw": payload,
    }


def data_quality_query(column_name: str | None = None) -> dict:
    """Track 4 — column-level reliability explanation."""
    if column_name:
        prompt = f"How reliable is the {column_name} column?"
    else:
        prompt = "What are the dataset reliability issues I should know about?"
    payload = _call_mas(prompt)
    if payload.get("fallback"):
        return payload
    return {
        "narrative": _final_text(payload),
        "rows": _function_output(payload, "fn_data_quality_lookup"),
        "raw": payload,
    }


def sql_keyword_search(query_text: str, num_results: int = 5,
                       state_filter: str | None = None) -> list[dict]:
    """SQL LIKE keyword fallback when VS is unavailable or returns nothing."""
    from db import query as db_query, _interpolate_params
    terms = [t.strip() for t in query_text.lower().split() if len(t.strip()) > 2]
    if not terms:
        terms = [query_text.lower().strip()]

    # Build parameterized LIKE clauses — one %s placeholder per term.
    params = []
    like_parts = []
    for t in terms[:3]:
        like = f"%{t}%"
        like_parts.append(
            "(LOWER(COALESCE(f.capability, '')) LIKE %s "
            "OR LOWER(COALESCE(f.description, '')) LIKE %s)"
        )
        params.extend([like, like])

    where = f"({' OR '.join(like_parts)}) AND f.unique_id IS NOT NULL"

    if state_filter:
        where += " AND (UPPER(TRIM(f.resolved_state_nfhs)) = UPPER(%s) OR UPPER(TRIM(f.address_state)) = UPPER(%s))"
        params.extend([state_filter, state_filter])

    sql = f"""
        SELECT f.unique_id, f.name, f.address_city, f.address_state,
               f.geo_confidence, f.capability,
               t.overall_score, t.n_sources
        FROM facilities_enriched f
        LEFT JOIN trust_scores t ON f.unique_id = t.facility_id
        WHERE {where}
        ORDER BY COALESCE(t.overall_score, 0) DESC
        LIMIT {int(num_results)}
    """
    try:
        rows = db_query(sql, params)
        for r in rows:
            r.setdefault("match_reason", f"Keyword match on capability/description: {query_text}")
        return rows
    except Exception as exc:
        print(f"[agents] SQL keyword fallback failed: {exc}")
        return []


def vector_search(query_text: str, num_results: int = 5,
                  state_filter: str | None = None) -> list[dict]:
    """Direct VS query (fallback when MAS is unavailable)."""
    url = os.getenv("VS_ENDPOINT_URL")
    index = os.getenv("VS_INDEX_NAME")
    token = _token()
    if not url or not index or not token:
        return []
    body = {
        "query_text": query_text,
        "columns": ["unique_id", "name", "address_city", "resolved_state_nfhs",
                    "latitude", "longitude", "capability"],
        "num_results": num_results,
    }
    if state_filter:
        body["filters_json"] = json.dumps({"resolved_state_nfhs": state_filter.upper()})
    try:
        r = requests.post(
            f"{url}/indexes/{index}/query",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        r.raise_for_status()
        data = r.json().get("result", {}).get("data_array", [])
        cols = ["unique_id", "name", "address_city", "resolved_state_nfhs",
                "latitude", "longitude", "capability", "score"]
        return [dict(zip(cols, row)) for row in data]
    except requests.RequestException:
        return []
