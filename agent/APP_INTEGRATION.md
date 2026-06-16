# AI layer → App integration guide

How `app/agents.py` and `app/app.yaml` connect to the deployed MAS supervisor and Vector Search index.

**Status (as of latest update):** `app/agents.py` and `app/app.yaml` are up to date — all three issues described in the original TL;DR have been fixed. This doc is preserved as a reference for the deployed contract and degraded-mode behavior.

---

## TL;DR — three changes (DONE)

1. **`app/agents.py`** — fixed. Supervisor is router-shaped (NL in, NL out via OpenAI Responses). Request body uses `{"input": [...]}`. VS and SQL keyword fallback paths are wired.
2. **`app/app.yaml`** — fixed. Values are inlined; `DATABRICKS_TOKEN` secret binding replaces the broken `valueFrom` references. `GENIE_SPACE_ID` is the only remaining gap (Genie tab shows a placeholder).
3. **`VS_TOKEN`** — dropped. `DATABRICKS_TOKEN` covers both MAS and VS. `MAS_TOKEN` kept as back-compat fallback only.

---

## 1. Rewrite `app/agents.py`

### The deployed contract

| Item | Value |
|---|---|
| Endpoint name | `mas-ec9865c6-endpoint` (auto-generated from supervisor tile_id) |
| Full URL | `https://dbc-728fcaa0-4c43.cloud.databricks.com/serving-endpoints/mas-ec9865c6-endpoint/invocations` |
| Request body | `{"input": [{"role": "user", "content": "<natural language>"}]}` (NOT `messages`) |
| Response shape | OpenAI Responses-style — final assistant message at `data["output"][-1]["content"][0]["text"]` |
| Routing | The supervisor picks one of `trust_agent` / `referral_agent` / `desert_agent` / `data_readiness_agent` based on the user's wording. The app **does not** select an agent. |
| Tool calls | Visible in `data["output"]` as `function_call` and `function_call_output` items — useful if the app wants the structured row data instead of the narrated text. |

### Drop-in replacement (~50 lines)

```python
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

# Single-token model: VS and MAS use the same workspace OAuth/PAT.
TOKEN_VARS = ("DATABRICKS_TOKEN", "MAS_TOKEN")  # back-compat


def _token() -> str | None:
    for v in TOKEN_VARS:
        t = os.getenv(v)
        if t:
            return t
    return None


def _mas_url() -> str | None:
    return os.getenv("MAS_ENDPOINT_URL")


def _call_mas(prompt: str) -> dict[str, Any]:
    """POST a natural-language prompt; return the parsed Responses payload.

    Returns {"error": ..., "fallback": True} if MAS is unreachable.
    """
    url, token = _mas_url(), _token()
    if not url or not token:
        return {"error": "MAS not configured", "fallback": True}
    try:
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"input": [{"role": "user", "content": prompt}]},
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as exc:
        return {"error": str(exc), "fallback": True}


def _final_text(payload: dict) -> str:
    """Extract the supervisor's final assistant message."""
    for item in reversed(payload.get("output", [])):
        if item.get("type") == "message" and item.get("role") == "assistant":
            for chunk in item.get("content", []):
                if chunk.get("type") == "output_text":
                    return chunk["text"]
    return ""


def _function_output(payload: dict, fn_name_suffix: str) -> list[dict]:
    """Pull the structured row data out of a function_call_output entry.

    Function names are emitted as 'workspace__facilitylens__<fn_name>'.
    """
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
    prompt = f"Find a facility for {query_text}"
    if state:
        prompt += f" in {state}"
    payload = _call_mas(prompt)
    if payload.get("fallback"):
        # VS-direct fallback path — the AI layer guarantees fn_referral_search
        # exists too, but the App's fallback should hit the index directly.
        return {**payload, "results": []}
    return {
        "narrative": _final_text(payload),
        "results": _function_output(payload, "fn_referral_search"),
        "raw": payload,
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
    """Track 4 — column-level reliability explanation. Pass None for full report."""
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
```

### What changed vs. the current `app/agents.py`

| Before | After | Why |
|---|---|---|
| `f"{endpoint}/agents/{agent}/invoke"` | POST directly to `endpoint` (which is the full `/invocations` URL) | The supervisor is one endpoint, not a tree |
| `json={"facility_id": ...}` | `json={"input": [{"role":"user","content": "<NL prompt>"}]}` | OpenAI Responses schema |
| `resp.json()` returned to caller | Two-layer extraction: `_final_text()` for narrative, `_function_output()` for structured rows | Pages need both — narrative for the badge, row for the evidence accordion |
| `call_mas("trust_agent", ...)` | App templates a prompt; supervisor picks the agent | Routing is a supervisor concern, not an app concern |
| No `data_quality_query()` | Added — Track 4 had no client | Closes the 4th-track gap |
| Two tokens (`VS_TOKEN`, `MAS_TOKEN`) | One: `DATABRICKS_TOKEN` (with `MAS_TOKEN` fallback) | They're the same OAuth/PAT |

### VS direct path (referral fallback)

If `MAS_ENDPOINT_URL` is unset, the app should degrade to a direct VS query. The deployed VS index is still queryable via the SDK or REST. Suggested helper (not implemented above — wire only if MAS goes down during demo):

```python
def vector_search(query_text: str, num_results: int = 5,
                  state_filter: str | None = None) -> list[dict]:
    url = f"{os.environ['VS_ENDPOINT_URL']}/indexes/{os.environ['VS_INDEX_NAME']}/query"
    body = {
        "query_text": query_text,
        "columns": ["unique_id", "name", "address_city", "resolved_state_nfhs",
                    "latitude", "longitude", "capability"],
        "num_results": num_results,
    }
    if state_filter:
        body["filters_json"] = json.dumps({"resolved_state_nfhs": state_filter.upper()})
    r = requests.post(url, json=body,
                      headers={"Authorization": f"Bearer {_token()}"}, timeout=30)
    r.raise_for_status()
    data = r.json().get("result", {}).get("data_array", [])
    cols = ["unique_id", "name", "address_city", "resolved_state_nfhs",
            "latitude", "longitude", "capability", "score"]
    return [dict(zip(cols, row)) for row in data]
```

Note column names: `address_stateOrRegion` no longer exists post-medallion refactor — use `address_state` and `resolved_state_nfhs` from the gold schema.

---

## 2. Rewrite `app/app.yaml`

### Current state — broken

```yaml
- name: MAS_ENDPOINT_URL
  valueFrom: mas_endpoint_url    # ← no DAB resource named mas_endpoint_url
- name: VS_TOKEN
  valueFrom: vs_token            # ← same
- name: GENIE_SPACE_ID
  valueFrom: genie_space_id      # ← Genie not built yet (data team owns)
- name: AIBI_DASHBOARD_URL
  valueFrom: aibi_dashboard_url  # ← AIBI not built yet (data team owns)
```

`valueFrom: <x>` looks up `resources.<x>` in the Asset Bundle. We don't have a `databricks.yml` declaring those, so the app will fail to start with "no such binding".

### Recommended — inline what we have, defer what we don't

```yaml
command:
  - "python"
  - "app.py"

env:
  # --- Lakebase (real secret binding — keep valueFrom) ---
  - name: PGHOST
    valueFrom: lakebase_host
  - name: PGPORT
    valueFrom: lakebase_port
  - name: PGDATABASE
    valueFrom: lakebase_database
  - name: PGUSER
    valueFrom: lakebase_user
  - name: PGPASSWORD
    valueFrom: lakebase_password
  - name: PGSCHEMA
    value: "facilitylens"

  # --- AI layer (deployed; URLs are stable) ---
  - name: MAS_ENDPOINT_URL
    value: "https://dbc-728fcaa0-4c43.cloud.databricks.com/serving-endpoints/mas-ec9865c6-endpoint/invocations"
  - name: VS_ENDPOINT_URL
    value: "https://dbc-728fcaa0-4c43.cloud.databricks.com/api/2.0/vector-search/endpoints/facilitylens-vs-endpoint"
  - name: VS_INDEX_NAME
    value: "workspace.facilitylens.facilitylens_facility_index"

  # --- Single workspace token (covers MAS + VS) ---
  - name: DATABRICKS_TOKEN
    valueFrom: databricks_token   # secret binding — workspace PAT or OAuth

  # --- Data-team-owned (TODO: data team will provide values) ---
  # - name: GENIE_SPACE_ID
  #   value: "<filled in once data team creates the Genie Space>"
  # - name: AIBI_DASHBOARD_URL
  #   value: "<filled in once data team publishes the AIBI dashboard>"

  - name: DATABRICKS_HOST
    value: "https://dbc-728fcaa0-4c43.cloud.databricks.com"
```

### What still needs a binding

Only `PGPASSWORD` and `DATABRICKS_TOKEN` would be truly secret in a Lakebase-backed deployment. The current app authenticates to the SQL Warehouse via the App's workspace identity (`WorkspaceClient()`) and does not need a Postgres binding.

For local dev, use `.env` with literal values.

---

## 3. The `VS_TOKEN` foot-gun

Current code:

```python
token = os.getenv("VS_TOKEN") or os.getenv("MAS_TOKEN")
```

Both env vars resolve to the same workspace PAT/OAuth — there is no separate VS token. Drop `VS_TOKEN`, rename to `DATABRICKS_TOKEN`. Done in §2 above.

---

## 4. Degraded-mode behavior

When the AI layer is partially up (during initial VS sync or if MAS times out), routes should degrade gracefully. Suggested table for the app:

| Route | Healthy path | Degraded path | What the user sees |
|---|---|---|---|
| Trust Board (`/`) | SQL Warehouse `trust_scores` | None — SQL Warehouse is the only source | App shows error if warehouse is down. |
| Map View (`/map`) | SQL Warehouse `facilities_enriched` | None | Same — error |
| Facility Detail (`/facility/<id>`) | SQL Warehouse direct read of `trust_scores` + `facilities_enriched` | Same (MAS not called from this page) | Score and evidence accordions always shown from SQL data |
| Referral (`/referral`) | `referral_query` → MAS → VS fallback → SQL keyword fallback | Each layer degrades gracefully | Top results always rendered with badges; source footer explains path taken |
| Desert (`/desert`) | SQL Warehouse `district_desert_scores` | None | Same — error |
| Data Readiness (`/data-readiness`) | SQL Warehouse `data_quality_report` | None | Table always rendered from SQL; Genie tab shows placeholder if `GENIE_SPACE_ID` unset |
| My Work (`/my-work`) | SQL Warehouse `user_reviews` | None — `user_reviews` UC table must exist | All writes fail silently if table not created |

**Two rules**:
1. **Never block on MAS.** If `_call_mas` returns `{"fallback": True}`, fall through to VS then SQL keyword search rather than spinning.
2. **Never show a number without the citation.** If degraded mode means no narrative, still render the raw `capability` / `procedure` text from `facilities_enriched` next to the score.

---

## 5. Quick smoke test (after `app.yaml` and `agents.py` are updated)

```python
from app.agents import trust_query, referral_query, desert_query, data_quality_query

# Track 1 — score + cited text
print(trust_query("64f2848d-e9df-4e74-956d-ab95a1537040")["narrative"][:200])

# Track 2 — desert
print(desert_query("Kamrup", "Assam")["narrative"])

# Track 3 — referral (returns partial coverage until VS sync completes)
print(referral_query("cardiac surgery", "Maharashtra")["results"][:2])

# Track 4 — data readiness
print(data_quality_query("numberDoctors")["narrative"])
```

Expected: each call returns within ~30s. Track 1 mentions "This facility CLAIMS to…" and quotes raw capability text. Track 4 mentions "64.1%" and quotes the recommendation verbatim. Track 3 returns rows with `overall_score` and `similarity` keys. Track 2 names a tier (Confirmed Desert / Likely Desert / Data Gap / Adequate).

---

## 6. Open questions for the app dev

These are choices we left to the app side — surface them when you start:

1. **Render narrative or row?** For Tracks 1, 2, 4 the supervisor returns both. The narrative is the "judge-friendly" answer; the row is what powers badges and structured tables. Most pages will want both — narrative as the headline, row as the evidence accordion below.
2. **Streaming vs batch?** The supervisor endpoint streams if requested. We're calling it as a batch POST; switching to streaming changes the client and is probably not worth it for a 6-hour hackathon.
3. **Caching?** Each MAS call is ~5–30s. For the demo, cache `trust_query(id)` results in-process (LRU 256) so revisiting a facility is instant.
4. **Error UX?** `{"error": str, "fallback": True}` is the contract. Pages should show "AI assistant unavailable — showing raw data" and fall back per §4.

---

## References

- `agent/DESIGN.md` — full architecture and decisions (KA dropped, routing logic, citation rules)
- `agent/README.md` — how to provision / re-provision the AI layer; validation queries
- `app/DESIGN_DOC.md` — app-side architecture (predates the deployed AI layer)
- `docs/track1-plan.md`, `docs/track2-plan.md` — current canonical track scope
- `CLAUDE.md` — project-wide contracts and contracts table
