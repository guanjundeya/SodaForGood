"""FacilityLens — API-first orchestrator for the AI/agent layer.

DEFERRED: this layer targets the pre-redesign schema; T3/T4 will be redesigned
against the new gold contract (see `docs/context/gold-design.md`). Kept in the
tree for reference and as a starting point for the eventual rewrite.

This script owns the AI services that the App calls. It does NOT build any
gold/silver tables — those are produced by `scripts/silver/*.sql` and
`scripts/gold/*.sql`. This orchestrator only reads from the gold tables and
creates Vector Search + Agent Bricks artifacts on top.

Steps:
    1. preflight   — verify ai_classify, VS API, Agent Bricks API, gold tables ready
    2. vs          — call vs_setup.create_index() (source projection + endpoint + index)
    3. agents      — call agent_bricks_setup.create_supervisor() (UC fns + KA + MAS)
    4. all         — preflight → vs → agents

Usage:
    DATABRICKS_CONFIG_PROFILE=hackathon python agent/ds1_setup.py preflight
    DATABRICKS_CONFIG_PROFILE=hackathon python agent/ds1_setup.py all

All operations are idempotent.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

import vs_setup
import agent_bricks_setup

WAREHOUSE_ID = "bbb24d4d4d3c9e07"
CATALOG = "workspace"
SCHEMA = "facilitylens"

# Gold tables this layer depends on (owned by the data team).
REQUIRED_GOLD_TABLES = (
    "facilities_enriched",
    "trust_scores",
    "district_desert_scores",
    "data_quality_report",
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("agent")


def run_sql(w: WorkspaceClient, sql: str, *, warehouse_id: str = WAREHOUSE_ID, timeout_s: int = 600) -> list[list]:
    """Execute SQL synchronously via Statement Execution API. Returns rows or raises."""
    resp = w.statement_execution.execute_statement(
        statement=sql,
        warehouse_id=warehouse_id,
        wait_timeout="50s",
    )
    state = resp.status.state
    statement_id = resp.statement_id
    deadline = time.time() + timeout_s
    while state in (StatementState.PENDING, StatementState.RUNNING) and time.time() < deadline:
        time.sleep(2)
        resp = w.statement_execution.get_statement(statement_id)
        state = resp.status.state
    if state != StatementState.SUCCEEDED:
        msg = resp.status.error.message if resp.status.error else "unknown error"
        raise RuntimeError(f"SQL failed [{state}]: {msg}\nSQL: {sql[:200]}...")
    rows = resp.result.data_array if resp.result else []
    return rows or []


# ---------- Step 1: pre-flight ----------

def preflight(w: WorkspaceClient) -> dict:
    """Verify every capability the AI layer depends on. Raises on any blocker."""
    log.info("Pre-flight #1: ai_classify on warehouse %s", WAREHOUSE_ID)
    rows = run_sql(
        w,
        "SELECT ai_classify('cardiac surgery and bypass', "
        "ARRAY('general_only','basic_specialty','advanced_specialty','surgical_center')) AS test",
    )
    label = rows[0][0] if rows and rows[0] else None
    assert label in {"general_only", "basic_specialty", "advanced_specialty", "surgical_center"}, (
        f"ai_classify returned unexpected label: {label}"
    )
    log.info("  ✓ ai_classify → %s", label)

    log.info("Pre-flight #2: Vector Search API reachable")
    endpoints = list(w.vector_search_endpoints.list_endpoints())
    log.info("  ✓ VS API reachable (%d endpoints visible)", len(endpoints))

    log.info("Pre-flight #3: required gold tables exist")
    rows = run_sql(w, f"SHOW TABLES IN {CATALOG}.{SCHEMA}")
    present = {row[1] for row in rows}
    missing = [t for t in REQUIRED_GOLD_TABLES if t not in present]
    if missing:
        raise RuntimeError(
            f"Gold tables missing in {CATALOG}.{SCHEMA}: {missing}. "
            f"Run the data team's pipeline first: `databricks bundle run "
            f"facilitylens_pipeline --profile hackathon`."
        )
    counts = {}
    for t in REQUIRED_GOLD_TABLES:
        rows = run_sql(w, f"SELECT COUNT(*) FROM {CATALOG}.{SCHEMA}.{t}")
        counts[t] = int(rows[0][0])
        log.info("  ✓ %s: %d rows", t, counts[t])

    log.info("Pre-flight #4: write access to %s.%s for VS source projection", CATALOG, SCHEMA)
    try:
        run_sql(w, f"CREATE OR REPLACE TABLE {CATALOG}.{SCHEMA}._agent_perm_test (x INT)")
        run_sql(w, f"DROP TABLE {CATALOG}.{SCHEMA}._agent_perm_test")
        log.info("  ✓ schema is writable (needed for facility_index_source + UC functions)")
    except Exception as exc:
        raise RuntimeError(
            f"Cannot write to {CATALOG}.{SCHEMA}. Schema owner must run:\n"
            f"  GRANT USE CATALOG ON CATALOG {CATALOG} TO `{w.current_user.me().user_name}`;\n"
            f"  GRANT USE SCHEMA, CREATE TABLE, MODIFY, SELECT ON SCHEMA {CATALOG}.{SCHEMA} "
            f"TO `{w.current_user.me().user_name}`;\nUnderlying error: {exc}"
        )

    log.info("All pre-flight checks passed.")
    return {"ai_classify": label, **counts}


# ---------- Entrypoint ----------

def cmd_all(w: WorkspaceClient) -> None:
    preflight(w)
    log.info("Step 2: Vector Search (source projection + endpoint + delta-sync index)")
    vs_setup.create_index(w)
    log.info("Step 3: Agent Bricks (UC functions + KA + MAS)")
    agent_bricks_setup.create_supervisor(w)
    log.info("AI layer setup complete.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "step",
        choices=["preflight", "vs", "agents", "all"],
        help="Which step to run",
    )
    args = parser.parse_args()
    w = WorkspaceClient()
    if args.step == "preflight":
        preflight(w)
    elif args.step == "vs":
        vs_setup.create_index(w)
    elif args.step == "agents":
        agent_bricks_setup.create_supervisor(w)
    elif args.step == "all":
        cmd_all(w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
