"""Agent Bricks setup — UC functions + Knowledge Assistant + MAS Supervisor.

Idempotent: re-running upserts.

Architecture (one MAS endpoint, four sub-agents — one per hackathon track):

    facilitylens-mas-supervisor (REST endpoint)
    ├── trust_agent           — Track 1 — UC: fn_trust_lookup
    ├── referral_agent        — Track 3 — UC: fn_referral_search
    ├── desert_agent          — Track 2 — UC: fn_desert_lookup
    ├── data_readiness_agent  — Track 4 — UC: fn_data_quality_lookup
    └── KA tool               — facilitylens-ka (cited evidence over the VS index)

This module owns:
  * UC function DDL (deterministic SQL, version-controlled here)
  * The MAS agents config (returned for the orchestrator to pass to MCP)

It does NOT own:
  * KA / MAS endpoint creation — Agent Bricks public SDK surface is not yet
    stable. The orchestrator runs `mcp__databricks__manage_ka` and
    `mcp__databricks__manage_mas` with the configs returned from here.
    See agent/README.md for the runbook.

Env vars produced (by the MCP `manage_mas` step, not this script directly):
    MAS_ENDPOINT_URL=https://<host>/serving-endpoints/<name>/invocations
    MAS_TOKEN  (workspace PAT or OAuth token)
"""

from __future__ import annotations

import logging

from databricks.sdk import WorkspaceClient

CATALOG = "workspace"
SCHEMA = "facilitylens"
VS_INDEX = f"{CATALOG}.{SCHEMA}.facilitylens_facility_index"

KA_NAME = "facilitylens-ka"
MAS_NAME = "facilitylens-mas-supervisor"

UC_TRUST_FN = f"{CATALOG}.{SCHEMA}.fn_trust_lookup"
UC_DESERT_FN = f"{CATALOG}.{SCHEMA}.fn_desert_lookup"
UC_REFERRAL_FN = f"{CATALOG}.{SCHEMA}.fn_referral_search"
UC_DATA_QUALITY_FN = f"{CATALOG}.{SCHEMA}.fn_data_quality_lookup"

WAREHOUSE_ID = "bbb24d4d4d3c9e07"

log = logging.getLogger("agent.bricks")


# ---------- SQL helper ----------

def _run_sql(w: WorkspaceClient, sql: str) -> None:
    import time
    from databricks.sdk.service.sql import StatementState

    resp = w.statement_execution.execute_statement(
        statement=sql, warehouse_id=WAREHOUSE_ID, wait_timeout="50s"
    )
    state = resp.status.state
    deadline = time.time() + 300
    while state in (StatementState.PENDING, StatementState.RUNNING) and time.time() < deadline:
        time.sleep(2)
        resp = w.statement_execution.get_statement(resp.statement_id)
        state = resp.status.state
    if state != StatementState.SUCCEEDED:
        err = resp.status.error.message if resp.status.error else "unknown"
        raise RuntimeError(f"SQL failed: {err}\n{sql[:300]}")


# ---------- UC functions ----------

def _create_uc_functions(w: WorkspaceClient) -> None:
    """Register the four sub-agent backends as UC functions.

    Track 1 — fn_trust_lookup: returns subscores PLUS raw cited text
      (capability/procedure/description) joined from facilities_enriched, so
      the supervisor can surface evidence in one round-trip.

    Track 3 — fn_referral_search: VECTOR_SEARCH ⨝ trust_scores, re-ranked
      0.6*trust + 0.4*similarity. Filters on resolved_state_nfhs (canonical),
      not raw address_state. Drops rows with NULL trust (data integrity).

    Track 2 — fn_desert_lookup: returns numbers; supervisor narrates them.

    Track 4 — fn_data_quality_lookup: per-column coverage + recommendation.
    """
    log.info("Registering UC function: %s", UC_TRUST_FN)
    _run_sql(
        w,
        f"""
CREATE OR REPLACE FUNCTION {UC_TRUST_FN}(p_facility_id STRING)
RETURNS TABLE(
  facility_id STRING, name STRING,
  overall_score DOUBLE,
  source_count_score DOUBLE, domain_diversity_score DOUBLE,
  completeness_score DOUBLE, digital_activity_score DOUBLE,
  claim_specificity_score DOUBLE, text_quality_score DOUBLE,
  cluster_score DOUBLE, consistency_flag BOOLEAN,
  n_sources INT, n_distinct_domains INT, n_fields_populated INT,
  evidence_summary STRING,
  capability STRING, procedure STRING, description STRING,
  address_city STRING, address_state STRING, resolved_state_nfhs STRING,
  geo_confidence STRING
)
COMMENT 'Track 1 — Trust score breakdown PLUS raw cited text for one facility. Returns capability/procedure/description so callers can render evidence without a second lookup.'
RETURN
  SELECT t.facility_id, fe.name,
         t.overall_score,
         t.source_count_score, t.domain_diversity_score,
         t.completeness_score, t.digital_activity_score,
         t.claim_specificity_score, t.text_quality_score,
         t.cluster_score, t.consistency_flag,
         CAST(t.n_sources AS INT), CAST(t.n_distinct_domains AS INT),
         CAST(t.n_fields_populated AS INT), t.evidence_summary,
         fe.capability, fe.procedure, fe.description,
         fe.address_city, fe.address_state, fe.resolved_state_nfhs,
         fe.geo_confidence
  FROM {CATALOG}.{SCHEMA}.trust_scores t
  LEFT JOIN {CATALOG}.{SCHEMA}.facilities_enriched fe
    ON t.facility_id = fe.unique_id
  WHERE t.facility_id = p_facility_id
        """,
    )

    log.info("Registering UC function: %s", UC_DESERT_FN)
    _run_sql(
        w,
        f"""
CREATE OR REPLACE FUNCTION {UC_DESERT_FN}(p_district STRING, p_state STRING)
RETURNS TABLE(
  district_name STRING, state_ut STRING, facility_count INT,
  avg_trust_score DOUBLE, health_burden_index DOUBLE,
  facility_supply_index DOUBLE, desert_score DOUBLE, desert_tier STRING
)
COMMENT 'Track 2 — Desert score and contributing factors for one district. Caller (supervisor) is expected to narrate the result in 2 sentences: tier + dominant burden factor.'
RETURN
  SELECT district_name, state_ut, facility_count,
         avg_trust_score, health_burden_index,
         facility_supply_index, desert_score, desert_tier
  FROM {CATALOG}.{SCHEMA}.district_desert_scores
  WHERE UPPER(TRIM(district_name)) = UPPER(TRIM(p_district))
    AND UPPER(TRIM(state_ut))      = UPPER(TRIM(p_state))
        """,
    )

    log.info("Registering UC function: %s", UC_REFERRAL_FN)
    _run_sql(
        w,
        f"""
CREATE OR REPLACE FUNCTION {UC_REFERRAL_FN}(p_query_text STRING, p_state STRING)
RETURNS TABLE(
  unique_id STRING, name STRING, address_city STRING,
  address_state STRING, resolved_state_nfhs STRING,
  latitude DOUBLE, longitude DOUBLE, geo_confidence STRING,
  overall_score DOUBLE, n_sources INT,
  capability STRING, match_reason STRING, similarity DOUBLE
)
COMMENT 'Track 3 — Top-3 trust-weighted facility match for a referral query. Uses VECTOR_SEARCH on the FacilityLens index, then re-ranks 0.6*trust + 0.4*similarity. Filters on resolved_state_nfhs (canonical NFHS-aligned form).'
RETURN
  WITH vs AS (
    SELECT * FROM VECTOR_SEARCH(
      index => '{VS_INDEX}',
      query => p_query_text,
      num_results => 10
    )
  ),
  joined AS (
    SELECT v.unique_id, v.name, v.address_city, v.address_state,
           v.resolved_state_nfhs,
           v.latitude, v.longitude,
           v.geo_confidence, v.capability,
           t.overall_score, CAST(t.n_sources AS INT) AS n_sources,
           v.search_score AS similarity,
           CONCAT('Matched on capability/procedure: ',
             SUBSTR(COALESCE(v.capability, ''), 1, 120)
           ) AS match_reason
    FROM vs v
    INNER JOIN {CATALOG}.{SCHEMA}.trust_scores t ON v.unique_id = t.facility_id
    WHERE t.overall_score IS NOT NULL
      AND (p_state IS NULL
           OR UPPER(TRIM(v.resolved_state_nfhs)) = UPPER(TRIM(p_state))
           OR UPPER(TRIM(v.address_state))       = UPPER(TRIM(p_state)))
  )
  SELECT unique_id, name, address_city, address_state, resolved_state_nfhs,
         latitude, longitude, geo_confidence,
         overall_score, n_sources, capability, match_reason, similarity
  FROM joined
  ORDER BY (0.6 * overall_score + 0.4 * similarity * 100) DESC
  LIMIT 3
        """,
    )

    log.info("Registering UC function: %s", UC_DATA_QUALITY_FN)
    _run_sql(
        w,
        f"""
CREATE OR REPLACE FUNCTION {UC_DATA_QUALITY_FN}(p_column_name STRING)
RETURNS TABLE(
  column_name STRING, total_rows INT,
  true_missing_count INT, true_missing_pct DOUBLE,
  consistency_issues INT, recommendation STRING
)
COMMENT 'Track 4 — Per-column coverage + recommendation from data_quality_report. Pass NULL for the full 9-row report. Caller must quote the recommendation field verbatim.'
RETURN
  SELECT column_name, CAST(total_rows AS INT),
         CAST(true_missing_count AS INT), true_missing_pct,
         CAST(consistency_issues AS INT), recommendation
  FROM {CATALOG}.{SCHEMA}.data_quality_report
  WHERE p_column_name IS NULL
     OR LOWER(column_name) = LOWER(p_column_name)
        """,
    )


# ---------- Knowledge Assistant config (for MCP manage_ka) ----------

KA_SYSTEM_PROMPT = (
    "You are FacilityLens Knowledge Assistant. Answer questions about specific Indian "
    "healthcare facilities using ONLY the facility_index_source rows that are retrieved.\n\n"
    "Strict rules:\n"
    "1. ALWAYS prefix every claim with 'This facility CLAIMS to…' — never assert as verified fact.\n"
    "2. Quote the raw field text verbatim (capability / procedure / equipment / description). "
    "Do not paraphrase, summarize, or interpret.\n"
    "3. If a field is empty or missing, say exactly 'No data available for this field.'\n"
    "4. When asked about reliability, include the trust score and evidence_summary if visible.\n"
    "5. Never invent facilities, addresses, capacities, or services that are not in the retrieved rows."
)


def ka_config() -> dict:
    """Config for `mcp__databricks__manage_ka` action=create_or_update."""
    return {
        "name": KA_NAME,
        "description": "Cited evidence over the FacilityLens VS index. Mounted as a tool inside the MAS supervisor.",
        "vector_search_index": VS_INDEX,
        "system_prompt": KA_SYSTEM_PROMPT,
    }


# ---------- MAS supervisor config (for MCP manage_mas) ----------

def _mas_agents_config() -> list[dict]:
    """Four sub-agents (one per track) wired to UC functions.

    The descriptions double as routing hints AND post-processing instructions
    the supervisor follows after the function returns.
    """
    return [
        {
            "name": "trust_agent",
            "track": 1,
            "description": (
                "Track 1 — Look up the trust score breakdown AND raw cited text for ONE facility. "
                "Use when the user asks about a specific facility's reliability, score, sources, "
                "evidence, or what it claims to do. "
                "Inputs: facility_id (unique_id from facilities). "
                "After calling fn_trust_lookup, present the score with a 1-sentence summary AND quote "
                "the raw capability/procedure/description text verbatim. Never assert capabilities as "
                "verified — prefix with 'This facility CLAIMS to…'."
            ),
            "uc_function_name": UC_TRUST_FN,
        },
        {
            "name": "referral_agent",
            "track": 3,
            "description": (
                "Track 3 — Find the top-3 facilities matching a clinical-need query, ranked by "
                "0.6*trust + 0.4*semantic_similarity. Use when the user asks 'where can I refer a "
                "patient for X', 'find a facility for Y', or names a specialty + region. "
                "Inputs: query_text (the clinical need in plain English), state (optional, NFHS-aligned "
                "name e.g. 'RAJASTHAN' or natural form 'Rajasthan'). "
                "Always show the trust score and a 1-line match_reason for each result; never recommend "
                "a Red-tier (overall_score<40) facility unless no alternative exists."
            ),
            "uc_function_name": UC_REFERRAL_FN,
        },
        {
            "name": "desert_agent",
            "track": 2,
            "description": (
                "Track 2 — Look up the medical-desert score and contributing health-burden factors for "
                "a district. Use when the user asks about access gaps, deserts, or underserved districts. "
                "Inputs: district, state. "
                "After calling fn_desert_lookup, summarize in 2 sentences: (1) the desert_tier and the "
                "headline number — facility_count if Data Gap or Likely Desert, avg_trust_score if "
                "Confirmed Desert; (2) the dominant health burden — pick the highest of the indicators "
                "in the row. Never invent percentages not present in the function output."
            ),
            "uc_function_name": UC_DESERT_FN,
        },
        {
            "name": "data_readiness_agent",
            "track": 4,
            "description": (
                "Track 4 — Explain dataset reliability for a specific column or the full audit. Use when "
                "the user asks 'how reliable is X', 'why is X missing', 'what should I fix', or 'can I "
                "trust this dataset'. "
                "Input: column_name (one of numberDoctors / capacity / yearEstablished / "
                "recency_of_page_update / address_zipOrPostcode / latitude / capability / procedure / "
                "equipment) or NULL for the full report. "
                "Always quote the `recommendation` field verbatim — it is the canonical guidance from "
                "the data team. Lead with the true_missing_pct number."
            ),
            "uc_function_name": UC_DATA_QUALITY_FN,
        },
    ]


def mas_config() -> dict:
    """Config for `mcp__databricks__manage_mas` action=create_or_update."""
    return {
        "name": MAS_NAME,
        "description": "FacilityLens supervisor — routes between four track-aligned sub-agents and the cited-evidence KA.",
        "agents": _mas_agents_config(),
        "tools": [{"type": "ka", "name": KA_NAME}],
    }


# ---------- Orchestrator entry point ----------

def create_supervisor(w: WorkspaceClient) -> dict:
    """Register UC functions; return KA + MAS configs for the MCP runbook step.

    The KA + MAS endpoints themselves are created by the orchestrator via MCP
    actions `manage_ka` and `manage_mas` — see agent/README.md for the exact
    invocations. We do not call those from the SDK because the Agent Bricks
    surface is not yet stable in the public databricks-sdk.
    """
    _create_uc_functions(w)
    host = w.config.host.rstrip("/")
    out = {
        "uc_functions": [UC_TRUST_FN, UC_REFERRAL_FN, UC_DESERT_FN, UC_DATA_QUALITY_FN],
        "ka": ka_config(),
        "mas": mas_config(),
        "MAS_ENDPOINT_URL_TEMPLATE": f"{host}/serving-endpoints/{MAS_NAME}/invocations",
    }
    log.info("UC functions registered. Run the MCP create_or_update steps in agent/README.md to provision KA + MAS.")
    log.info("  KA name:  %s", KA_NAME)
    log.info("  MAS name: %s", MAS_NAME)
    log.info("  4 sub-agents: trust_agent, referral_agent, desert_agent, data_readiness_agent")
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    create_supervisor(WorkspaceClient())
