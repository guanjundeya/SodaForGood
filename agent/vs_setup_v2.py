"""Provision the Track 3 Vector Search artifacts.

Two idempotent commands:

    python vs_setup_v2.py endpoint   # create + wait for ONLINE
    python vs_setup_v2.py index      # create delta-sync index + wait for READY

The endpoint and index are described in `docs/track3-plan.md §7` and
`docs/context/gold-design.md §5.2`. Source table:
    workspace.facilitylens_gold.facility_index_source       (CDF on)
Embedding column:
    embedding_text   (CONCAT_WS over description / capability / procedure / equipment / specialties)
Embedding model:
    databricks-gte-large-en   (Databricks-managed; no API key)
Primary key:
    facility_pk
"""
import argparse
import sys
import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound, ResourceAlreadyExists
from databricks.sdk.service.vectorsearch import (
    DeltaSyncVectorIndexSpecRequest,
    EmbeddingSourceColumn,
    EndpointType,
    PipelineType,
    VectorIndexType,
)


ENDPOINT_NAME = "facilitylens-vs-endpoint"
INDEX_NAME = "workspace.facilitylens_gold.facilitylens_facility_index"
SOURCE_TABLE = "workspace.facilitylens_gold.facility_index_source"
EMBEDDING_MODEL = "databricks-gte-large-en"
EMBEDDING_SOURCE_COLUMN = "embedding_text"
PRIMARY_KEY = "facility_pk"


def _log(msg: str) -> None:
    print(f"[vs_setup_v2] {msg}", flush=True)


def ensure_endpoint(w: WorkspaceClient, *, timeout_s: int = 300) -> None:
    """Create the VS endpoint if missing; wait until ONLINE."""
    try:
        ep = w.vector_search_endpoints.get_endpoint(endpoint_name=ENDPOINT_NAME)
        _log(f"endpoint {ENDPOINT_NAME!r} already exists "
             f"(state={ep.endpoint_status.state if ep.endpoint_status else 'UNKNOWN'})")
    except NotFound:
        _log(f"creating endpoint {ENDPOINT_NAME!r} (STANDARD)")
        try:
            w.vector_search_endpoints.create_endpoint(
                name=ENDPOINT_NAME,
                endpoint_type=EndpointType.STANDARD,
            )
        except ResourceAlreadyExists:
            _log("endpoint appeared concurrently — continuing")

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        ep = w.vector_search_endpoints.get_endpoint(endpoint_name=ENDPOINT_NAME)
        state = ep.endpoint_status.state if ep.endpoint_status else None
        msg = ep.endpoint_status.message if ep.endpoint_status else ""
        _log(f"endpoint state = {state} {msg or ''}".strip())
        if str(state).endswith("ONLINE"):
            _log("endpoint is ONLINE")
            return
        if str(state).endswith("OFFLINE") or str(state).endswith("FAILED"):
            raise RuntimeError(f"endpoint reached terminal failure state: {state} ({msg})")
        time.sleep(15)
    raise TimeoutError(f"endpoint did not reach ONLINE within {timeout_s}s")


def ensure_index(w: WorkspaceClient, *, timeout_s: int = 1200) -> None:
    """Create the delta-sync index if missing; wait until ready (initial sync done)."""
    try:
        existing = w.vector_search_indexes.get_index(index_name=INDEX_NAME)
        _log(f"index {INDEX_NAME!r} already exists "
             f"(ready={getattr(existing.status, 'ready', None)})")
    except NotFound:
        _log(f"creating index {INDEX_NAME!r}")
        spec = DeltaSyncVectorIndexSpecRequest(
            source_table=SOURCE_TABLE,
            pipeline_type=PipelineType.TRIGGERED,
            embedding_source_columns=[
                EmbeddingSourceColumn(
                    name=EMBEDDING_SOURCE_COLUMN,
                    embedding_model_endpoint_name=EMBEDDING_MODEL,
                ),
            ],
        )
        try:
            w.vector_search_indexes.create_index(
                name=INDEX_NAME,
                endpoint_name=ENDPOINT_NAME,
                primary_key=PRIMARY_KEY,
                index_type=VectorIndexType.DELTA_SYNC,
                delta_sync_index_spec=spec,
            )
        except ResourceAlreadyExists:
            _log("index appeared concurrently — continuing")

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        idx = w.vector_search_indexes.get_index(index_name=INDEX_NAME)
        status = idx.status
        ready = bool(getattr(status, "ready", False))
        indexed = getattr(status, "indexed_row_count", None)
        msg = getattr(status, "message", "") or ""
        _log(f"index ready={ready} indexed_row_count={indexed} {msg}".strip())
        if ready:
            _log(f"index is READY ({indexed} rows indexed)")
            return
        time.sleep(20)
    raise TimeoutError(f"index did not become READY within {timeout_s}s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["endpoint", "index", "all"])
    args = parser.parse_args(argv)

    w = WorkspaceClient()

    if args.step in ("endpoint", "all"):
        ensure_endpoint(w)
    if args.step in ("index", "all"):
        ensure_index(w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
