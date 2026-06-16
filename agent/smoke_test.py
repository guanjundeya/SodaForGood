"""Quick wiring check for the VS index. Run 5 hand-picked queries and print top-3 each.

Usage:
    DATABRICKS_CONFIG_PROFILE=hackathon ./.venv/bin/python smoke_test.py

NOTE: Run while initial sync is still in progress and the result quality will
look thin (only the rows that have synced are searchable). Once `ready=true`,
re-run for a real quality read.
"""
import sys

from databricks.sdk import WorkspaceClient
from databricks.vector_search.client import VectorSearchClient


ENDPOINT = "facilitylens-vs-endpoint"
INDEX = "workspace.facilitylens_gold.facilitylens_facility_index"

QUERIES = [
    "cardiac surgery",
    "dialysis",
    "obstetric fistula repair",
    "MRI",
    "general surgery",
]

COLUMNS = [
    "facility_pk", "name", "address_city", "nfhs_state",
    "specialty_tags", "overall_score", "band",
    "embedding_text",
]


def main() -> int:
    w = WorkspaceClient()
    headers = w.config.authenticate()
    auth = headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    if not token:
        raise RuntimeError("could not resolve workspace token")
    vsc = VectorSearchClient(
        workspace_url=w.config.host,
        personal_access_token=token,
        disable_notice=True,
    )
    idx = vsc.get_index(endpoint_name=ENDPOINT, index_name=INDEX)

    for q in QUERIES:
        print(f"\n=== {q!r} ===")
        try:
            res = idx.similarity_search(
                query_text=q,
                columns=COLUMNS,
                num_results=3,
                query_type="HYBRID",
            )
        except Exception as exc:
            print(f"  ERROR: {exc}")
            continue
        rows = res.get("result", {}).get("data_array", []) if isinstance(res, dict) else []
        if not rows:
            print("  (no rows)")
            continue
        # data_array order matches `columns` plus a trailing similarity score
        for row in rows:
            rec = dict(zip(COLUMNS + ["score"], row))
            txt = (rec.get("embedding_text") or "")[:120].replace("\n", " ")
            print(
                f"  {rec.get('score', 0):.3f}  "
                f"trust={rec.get('overall_score')} {rec.get('band')}  "
                f"{rec.get('name')!r:40.40}  "
                f"{rec.get('address_city')!r:20.20} {rec.get('nfhs_state')!r}"
            )
            print(f"          tags={rec.get('specialty_tags')}")
            print(f"          text='{txt}...'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
