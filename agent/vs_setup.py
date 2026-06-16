"""Vector Search setup — endpoint + source projection + delta-sync index.

Idempotent: re-running upserts. Works on a clean workspace.

Owned by the AI/agent layer (DS1). Reads, never writes, the data team's tables:

Inputs (must exist):
    workspace.facilitylens.facilities_enriched   (Gold table, owned by DE)

Outputs (owned here):
    workspace.facilitylens.facility_index_source        (thin VS source projection w/ CDF)
    VS endpoint:    facilitylens-vs-endpoint            (STANDARD)
    VS index:       workspace.facilitylens.facilitylens_facility_index

Env vars produced (printed on success):
    VS_ENDPOINT_URL=https://<host>/api/2.0/vector-search/endpoints/facilitylens-vs-endpoint
    VS_INDEX_NAME=workspace.facilitylens.facilitylens_facility_index
"""

from __future__ import annotations

import logging
import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.vectorsearch import (
    DeltaSyncVectorIndexSpecRequest,
    EmbeddingSourceColumn,
    EndpointType,
    PipelineType,
    VectorIndexType,
)

WAREHOUSE_ID = "bbb24d4d4d3c9e07"
ENDPOINT_NAME = "facilitylens-vs-endpoint"
SOURCE_TABLE = "workspace.facilitylens.facility_index_source"
INDEX_NAME = "workspace.facilitylens.facilitylens_facility_index"
EMBEDDING_MODEL = "databricks-gte-large-en"

log = logging.getLogger("ds1.vs")


def _run_sql(w: WorkspaceClient, sql: str) -> None:
    from databricks.sdk.service.sql import StatementState

    resp = w.statement_execution.execute_statement(
        statement=sql, warehouse_id=WAREHOUSE_ID, wait_timeout="50s"
    )
    state = resp.status.state
    deadline = time.time() + 600
    while state in (StatementState.PENDING, StatementState.RUNNING) and time.time() < deadline:
        time.sleep(2)
        resp = w.statement_execution.get_statement(resp.statement_id)
        state = resp.status.state
    if state != StatementState.SUCCEEDED:
        err = resp.status.error.message if resp.status.error else "unknown"
        raise RuntimeError(f"SQL failed: {err}\n{sql[:200]}...")


def _ensure_source_table(w: WorkspaceClient) -> None:
    """Project facilities_enriched into a thin VS source with CDF enabled.

    facilities_enriched (DE-owned) already has cleaned text fields and snake_case
    columns; we just need a stable projection with `delta.enableChangeDataFeed`
    on so Vector Search delta-sync can stream changes.
    """
    log.info("Building source projection %s", SOURCE_TABLE)
    _run_sql(
        w,
        f"""
CREATE OR REPLACE TABLE {SOURCE_TABLE}
TBLPROPERTIES (delta.enableChangeDataFeed = true) AS
SELECT
  unique_id,
  name,
  address_city,
  address_state,            -- raw user-text state (display only)
  resolved_state_nfhs,      -- canonical NFHS-aligned state (use for filtering)
  resolved_district,
  address_pincode,          -- enables pincode-scoped filtering
  latitude,                 -- enables map plotting + client-side distance filter
  longitude,
  geo_confidence,
  capability,
  procedure,
  equipment,
  description,
  CONCAT_WS(' ',
    COALESCE(capability,  ''),
    COALESCE(procedure,   ''),
    COALESCE(equipment,   ''),
    COALESCE(description, '')
  ) AS free_text_concat
FROM workspace.facilitylens.facilities_enriched
        """,
    )


def _ensure_endpoint(w: WorkspaceClient) -> None:
    existing = {e.name for e in w.vector_search_endpoints.list_endpoints()}
    if ENDPOINT_NAME in existing:
        log.info("Endpoint %s already exists", ENDPOINT_NAME)
        return
    log.info("Creating endpoint %s (STANDARD)", ENDPOINT_NAME)
    w.vector_search_endpoints.create_endpoint(name=ENDPOINT_NAME, endpoint_type=EndpointType.STANDARD)


def _wait_endpoint_online(w: WorkspaceClient, timeout_s: int = 1200) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        ep = w.vector_search_endpoints.get_endpoint(ENDPOINT_NAME)
        state = ep.endpoint_status.state if ep.endpoint_status else None
        log.info("  endpoint state: %s", state)
        if str(state) == "EndpointStatusState.ONLINE" or (state and "ONLINE" in str(state)):
            return
        time.sleep(15)
    raise RuntimeError(f"Endpoint {ENDPOINT_NAME} did not reach ONLINE within {timeout_s}s")


def _ensure_index(w: WorkspaceClient) -> None:
    existing = [i.name for i in w.vector_search_indexes.list_indexes(endpoint_name=ENDPOINT_NAME)]
    if INDEX_NAME in existing:
        log.info("Index %s already exists; triggering sync", INDEX_NAME)
        try:
            w.vector_search_indexes.sync_index(INDEX_NAME)
        except Exception as exc:
            log.warning("sync_index failed (likely first sync still running): %s", exc)
        return
    log.info("Creating delta-sync index %s", INDEX_NAME)
    w.vector_search_indexes.create_index(
        name=INDEX_NAME,
        endpoint_name=ENDPOINT_NAME,
        primary_key="unique_id",
        index_type=VectorIndexType.DELTA_SYNC,
        delta_sync_index_spec=DeltaSyncVectorIndexSpecRequest(
            source_table=SOURCE_TABLE,
            embedding_source_columns=[
                EmbeddingSourceColumn(
                    name="free_text_concat",
                    embedding_model_endpoint_name=EMBEDDING_MODEL,
                )
            ],
            pipeline_type=PipelineType.TRIGGERED,
        ),
    )


def create_index(w: WorkspaceClient) -> dict:
    """Idempotent: source table + endpoint + index. Returns env-var contract."""
    _ensure_source_table(w)
    _ensure_endpoint(w)
    _wait_endpoint_online(w)
    _ensure_index(w)
    host = w.config.host.rstrip("/")
    contract = {
        "VS_ENDPOINT_URL": f"{host}/api/2.0/vector-search/endpoints/{ENDPOINT_NAME}",
        "VS_INDEX_NAME": INDEX_NAME,
    }
    log.info("VS contract for app team:")
    for k, v in contract.items():
        log.info("  %s=%s", k, v)
    return contract


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    create_index(WorkspaceClient())
