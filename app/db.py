"""Data access layer — reads/writes Unity Catalog tables via SQL Warehouse.

Queries route through the Databricks SQL Statements API. Bare table names
in callers are rewritten to their canonical schema:
  - facilities_enriched          → workspace.facilitylens_silver
  - trust_scores                 → workspace.facilitylens_gold
  - district_desert_scores       → workspace.facilitylens_gold
  - data_quality_report          → workspace.facilitylens_gold
  - user_reviews                 → workspace.facilitylens_gold

Includes an in-memory TTL cache for read queries to enable fast tab switching.
"""
import os
import re
import time
import threading
from uuid import uuid4
from functools import wraps

import pandas as pd
from databricks.sdk import WorkspaceClient


WAREHOUSE_ID = os.getenv("WAREHOUSE_ID", "bbb24d4d4d3c9e07")
SILVER_SCHEMA = "workspace.facilitylens_silver"
GOLD_SCHEMA = "workspace.facilitylens_gold"
TABLE_SCHEMA_MAP = {
    "facilities_enriched": SILVER_SCHEMA,
    "trust_scores": GOLD_SCHEMA,
    "district_desert_scores": GOLD_SCHEMA,
    "data_quality_report": GOLD_SCHEMA,
    "user_reviews": GOLD_SCHEMA,
}
CACHE_TTL = int(os.getenv("CACHE_TTL", "600"))  # seconds — 10 min by default

_lock = threading.Lock()
_ws_client = None
_query_cache = {}  # key: (sql, params_tuple) → (timestamp, result)


def _get_ws_client():
    global _ws_client
    if _ws_client is None:
        _ws_client = WorkspaceClient()
    return _ws_client


def _qualify_tables(sql):
    """Prefix bare table names with their canonical UC schema."""
    result = sql
    for t, schema in TABLE_SCHEMA_MAP.items():
        pattern = rf'(?<![.\w]){t}(?![.\w])'
        result = re.sub(pattern, f"{schema}.{t}", result)
    return result


def _interpolate_params(sql, params):
    """Interpolate params for the SQL Statements API (no bind param support)."""
    if not params:
        return sql
    safe_params = []
    for p in params:
        if p is None:
            safe_params.append("NULL")
        elif isinstance(p, (int, float)):
            safe_params.append(str(p))
        elif isinstance(p, (list, tuple)):
            items = ", ".join(f"'{str(v).replace(chr(39), chr(39)+chr(39))}'" for v in p)
            safe_params.append(f"({items})")
        else:
            safe_params.append(f"'{str(p).replace(chr(39), chr(39)+chr(39))}'")
    result = sql
    for sp in safe_params:
        result = result.replace("%s", sp, 1)
    return result


def _execute_sql(sql, params=None):
    """Execute SQL via Databricks SQL Statements API. Returns list of dicts."""
    import requests as _requests

    w = _get_ws_client()
    qualified_sql = _qualify_tables(sql)
    if params:
        qualified_sql = _interpolate_params(qualified_sql, params)

    headers = w.config.authenticate()
    host = w.config.host.rstrip("/")

    resp = _requests.post(
        f"{host}/api/2.0/sql/statements",
        json={
            "warehouse_id": WAREHOUSE_ID,
            "statement": qualified_sql,
            "wait_timeout": "30s",
        },
        headers=headers,
        timeout=45,
    )
    resp.raise_for_status()
    data = resp.json()

    state = data.get("status", {}).get("state")
    if state != "SUCCEEDED":
        error = data.get("status", {}).get("error", {})
        raise RuntimeError(f"SQL query failed: {error.get('message', state)}")

    manifest = data.get("manifest")
    if not manifest:
        return []

    columns = [c["name"] for c in manifest["schema"]["columns"]]
    rows = data.get("result", {}).get("data_array", [])
    return [dict(zip(columns, row)) for row in rows]


# --- Public API ---

def _cache_key(sql, params):
    return (sql.strip(), tuple(params) if params else ())


def query(sql, params=None):
    """Execute a read query with TTL cache. Returns list of row dicts."""
    key = _cache_key(sql, params)
    now = time.time()
    cached = _query_cache.get(key)
    if cached and (now - cached[0]) < CACHE_TTL:
        return cached[1]
    result = _execute_sql(sql, params)
    _query_cache[key] = (now, result)
    return result


def query_df(sql, params=None):
    """Execute a read query. Returns a DataFrame."""
    rows = query(sql, params)
    return pd.DataFrame(rows)


def execute(sql, params=None):
    """Execute a write statement (INSERT/UPDATE/DELETE). Invalidates cache."""
    _execute_sql(sql, params)
    _query_cache.clear()


def init_schema():
    """Verify tables are accessible on startup."""
    try:
        _execute_sql(f"SELECT 1 FROM {SILVER_SCHEMA}.facilities_enriched LIMIT 1")
        print("[db] Unity Catalog connection OK — facilities_enriched accessible")
    except Exception as e:
        print(f"[db.init_schema] Warning: {e}")
    try:
        _execute_sql(f"SELECT 1 FROM {GOLD_SCHEMA}.user_reviews LIMIT 1")
        print("[db] user_reviews table accessible")
    except Exception as e:
        print(f"[db.init_schema] user_reviews not ready: {e}")


def current_user(headers=None):
    """Resolve current Databricks Apps user from forwarded headers."""
    if headers:
        for key in ("X-Forwarded-Email", "X-Forwarded-User", "X-Forwarded-Preferred-Username"):
            v = headers.get(key)
            if v:
                return v
    return os.getenv("DEV_USER_ID", "anonymous@facilitylens.local")


def write_review(facility_id, user_id, action, value):
    """Insert a row into user_reviews. Prevents duplicates for same facility+user+action."""
    existing = _execute_sql(
        "SELECT review_id FROM user_reviews "
        "WHERE facility_id = %s AND user_id = %s AND action = %s LIMIT 1",
        (facility_id, user_id, action),
    )
    if existing:
        return existing[0]["review_id"]
    review_id = str(uuid4())
    execute(
        "INSERT INTO user_reviews (review_id, facility_id, user_id, action, value, created_at) "
        "VALUES (%s, %s, %s, %s, %s, current_timestamp())",
        (review_id, facility_id, user_id, action, value),
    )
    return review_id


def delete_review(review_id, user_id):
    execute(
        "DELETE FROM user_reviews WHERE review_id = %s AND user_id = %s",
        (review_id, user_id),
    )


def dismiss_flag(review_id):
    """Delete a `flag` user_reviews row regardless of who wrote it.

    Used by the T4 Data Readiness inbox so a steward can clear noise flags
    without impersonating the original flagger. Scoped to action='flag' so
    nothing else can be removed via this path.
    """
    execute(
        "DELETE FROM user_reviews WHERE review_id = %s AND action = 'flag'",
        (review_id,),
    )
