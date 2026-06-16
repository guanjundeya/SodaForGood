"""Structural EDA for the three bronze tables.

Goes deeper than ``eda_bronze.py``: profiles JSON/array shapes, parse rates,
domain extraction from ``source_urls``, format resolution for ``source_ids``,
cross-contamination patterns, and pulls a 100-row sample for the column
dictionary in ``docs/context/bronze-structure.md``.

Runs against Databricks via the SQL Statement Execution REST API (gRPC paths
are blocked by corp TLS). Uses the ``hackathon`` CLI profile.

Output: writes findings into ``/tmp/bronze_structure_findings.json``. The
human-readable doc is hand-assembled from those findings.

Run:  python3 scripts/eda_bronze_structure.py
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

WAREHOUSE = "bbb24d4d4d3c9e07"
SCHEMA = "workspace.facilitylens_bronze"
FACILITIES = f"{SCHEMA}.facilities"
PINCODE = f"{SCHEMA}.india_post_pincode_directory"
NFHS = f"{SCHEMA}.nfhs_5_district_health_indicators"
OUT = Path("/tmp/bronze_structure_findings.json")

# Columns where the cell contents are JSON arrays of strings (or claim to be).
JSON_ARRAY_STRING_COLS = [
    "capability",
    "procedure",
    "equipment",
    "specialties",
    "source_types",
    "source_urls",
    "phone_numbers",
    "websites",
    "affiliationTypeIds",
]

# Columns claiming to be JSON arrays but with unknown element type.
JSON_ARRAY_UNKNOWN_COLS = [
    "source_ids",  # Suspected: comma-delimited OR JSON array, must resolve.
]

# Columns with embedded JSON object structure.
JSON_OBJECT_COLS = ["coordinates"]


def run_sql(sql: str):
    payload = {
        "statement": sql,
        "warehouse_id": WAREHOUSE,
        "wait_timeout": "50s",
        "format": "JSON_ARRAY",
        "disposition": "INLINE",
    }
    out = subprocess.check_output(
        [
            "databricks",
            "--profile",
            "hackathon",
            "api",
            "post",
            "/api/2.0/sql/statements",
            "--json",
            json.dumps(payload),
        ]
    )
    d = json.loads(out)
    state = d.get("status", {}).get("state")
    if state != "SUCCEEDED":
        raise RuntimeError(
            f"{state}: {d.get('status', {}).get('error', {}).get('message', '')}\nSQL: {sql[:500]}"
        )
    cols = [c["name"] for c in d["manifest"]["schema"]["columns"]]
    rows = d.get("result", {}).get("data_array", []) or []
    return cols, rows


def profile_json_array_string(col: str) -> dict:
    """Parse rate, phantom rate, element-count distribution, top elements."""
    sql = f"""
    WITH parsed AS (
      SELECT
        `{col}` AS raw,
        TRY_CAST(FROM_JSON(`{col}`, 'array<string>') AS array<string>) AS arr
      FROM {FACILITIES}
      WHERE `{col}` IS NOT NULL AND LOWER(TRIM(`{col}`)) NOT IN ('null', '')
    )
    SELECT
      COUNT(*) AS total_nonempty,
      SUM(CASE WHEN arr IS NOT NULL THEN 1 ELSE 0 END) AS parses,
      SUM(CASE WHEN raw LIKE '[%]' THEN 1 ELSE 0 END) AS looks_array,
      SUM(CASE WHEN raw NOT LIKE '[%' THEN 1 ELSE 0 END) AS not_array_shape,
      SUM(CASE WHEN raw IN ('[]','[""]','["",""]','["","",""]','[null]') THEN 1 ELSE 0 END) AS phantom,
      AVG(SIZE(arr)) AS avg_elements,
      PERCENTILE(SIZE(arr), 0.5) AS median_elements,
      PERCENTILE(SIZE(arr), 0.25) AS p25_elements,
      PERCENTILE(SIZE(arr), 0.75) AS p75_elements,
      PERCENTILE(SIZE(arr), 0.9) AS p90_elements,
      MAX(SIZE(arr)) AS max_elements,
      AVG(SIZE(FILTER(arr, x -> x IS NOT NULL AND TRIM(x) <> ''))) AS avg_nonempty_elements
    FROM parsed
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_top_elements(col: str, limit: int = 15) -> list[dict]:
    sql = f"""
    SELECT LOWER(TRIM(elem)) AS e, COUNT(*) AS c
    FROM {FACILITIES}
    LATERAL VIEW EXPLODE(
      TRY_CAST(FROM_JSON(`{col}`, 'array<string>') AS array<string>)
    ) t AS elem
    WHERE `{col}` IS NOT NULL
      AND LOWER(TRIM(`{col}`)) NOT IN ('null','')
      AND elem IS NOT NULL AND TRIM(elem) <> ''
    GROUP BY 1 ORDER BY c DESC LIMIT {limit}
    """
    cols, rows = run_sql(sql)
    return [{"elem": r[0], "count": int(r[1])} for r in rows]


def profile_source_ids_format() -> dict:
    sql = f"""
    SELECT
      COUNT(*) AS total,
      SUM(CASE WHEN source_ids IS NULL OR LOWER(TRIM(source_ids)) IN ('null','') THEN 1 ELSE 0 END) AS missing,
      SUM(CASE WHEN source_ids LIKE '[%]' THEN 1 ELSE 0 END) AS looks_json_array,
      SUM(CASE WHEN source_ids = '[]' THEN 1 ELSE 0 END) AS json_empty,
      SUM(CASE WHEN source_ids LIKE '%,%' AND source_ids NOT LIKE '[%' THEN 1 ELSE 0 END) AS looks_csv,
      SUM(CASE WHEN source_ids NOT LIKE '%,%' AND source_ids NOT LIKE '[%'
                AND LOWER(TRIM(source_ids)) NOT IN ('null','') THEN 1 ELSE 0 END) AS single_token,
      SUM(CASE WHEN TRY_CAST(FROM_JSON(source_ids, 'array<string>') AS array<string>) IS NOT NULL THEN 1 ELSE 0 END) AS parses_as_json_array
    FROM {FACILITIES}
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_source_ids_size_distribution() -> dict:
    """Compare SIZE(SPLIT(',')) vs SIZE(FROM_JSON) to see which makes sense."""
    sql = f"""
    SELECT
      AVG(SIZE(SPLIT(source_ids, ','))) AS avg_split_csv,
      MAX(SIZE(SPLIT(source_ids, ','))) AS max_split_csv,
      AVG(SIZE(TRY_CAST(FROM_JSON(source_ids, 'array<string>') AS array<string>))) AS avg_size_json,
      MAX(SIZE(TRY_CAST(FROM_JSON(source_ids, 'array<string>') AS array<string>))) AS max_size_json
    FROM {FACILITIES}
    WHERE source_ids IS NOT NULL AND LOWER(TRIM(source_ids)) NOT IN ('null','')
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_source_urls_domains(limit: int = 30) -> list[dict]:
    """Extract registrable domains from source_urls and rank."""
    sql = f"""
    SELECT REGEXP_EXTRACT(url, '://([^/]+)', 1) AS domain, COUNT(*) AS hits
    FROM {FACILITIES}
    LATERAL VIEW EXPLODE(
      TRY_CAST(FROM_JSON(source_urls, 'array<string>') AS array<string>)
    ) t AS url
    WHERE source_urls IS NOT NULL
      AND LOWER(TRIM(source_urls)) NOT IN ('null','')
      AND url LIKE 'http%'
    GROUP BY 1 ORDER BY hits DESC LIMIT {limit}
    """
    cols, rows = run_sql(sql)
    return [{"domain": r[0], "hits": int(r[1])} for r in rows]


def profile_source_urls_distinct_domain_dist() -> dict:
    """Per-facility distinct domain count distribution."""
    sql = f"""
    WITH per_fac AS (
      SELECT
        unique_id,
        SIZE(ARRAY_DISTINCT(
          TRANSFORM(
            FILTER(
              TRY_CAST(FROM_JSON(source_urls, 'array<string>') AS array<string>),
              x -> x LIKE 'http%'
            ),
            x -> REGEXP_EXTRACT(x, '://([^/]+)', 1)
          )
        )) AS n_distinct_domains
      FROM {FACILITIES}
      WHERE source_urls IS NOT NULL AND LOWER(TRIM(source_urls)) NOT IN ('null','')
    )
    SELECT
      COUNT(*) AS facilities_with_urls,
      AVG(n_distinct_domains) AS avg,
      PERCENTILE(n_distinct_domains, 0.25) AS p25,
      PERCENTILE(n_distinct_domains, 0.5) AS p50,
      PERCENTILE(n_distinct_domains, 0.75) AS p75,
      PERCENTILE(n_distinct_domains, 0.9) AS p90,
      MAX(n_distinct_domains) AS max,
      SUM(CASE WHEN n_distinct_domains = 1 THEN 1 ELSE 0 END) AS only_one_domain,
      SUM(CASE WHEN n_distinct_domains >= 5 THEN 1 ELSE 0 END) AS five_or_more,
      SUM(CASE WHEN n_distinct_domains >= 10 THEN 1 ELSE 0 END) AS ten_or_more,
      SUM(CASE WHEN n_distinct_domains >= 15 THEN 1 ELSE 0 END) AS fifteen_or_more
    FROM per_fac
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_authoritative_sources() -> dict:
    """How many facilities have at least one .gov.in/.nic.in/pubmed/wikipedia URL."""
    sql = f"""
    SELECT
      SUM(CASE WHEN source_urls LIKE '%.gov.in%' OR source_urls LIKE '%.nic.in%'
                THEN 1 ELSE 0 END) AS gov_or_nic,
      SUM(CASE WHEN source_urls LIKE '%pmc.ncbi.nlm.nih.gov%' THEN 1 ELSE 0 END) AS pubmed,
      SUM(CASE WHEN source_urls LIKE '%wikipedia.org%' THEN 1 ELSE 0 END) AS wikipedia,
      SUM(CASE WHEN
        source_urls LIKE '%.gov.in%' OR source_urls LIKE '%.nic.in%'
        OR source_urls LIKE '%pmc.ncbi.nlm.nih.gov%' OR source_urls LIKE '%wikipedia.org%'
        THEN 1 ELSE 0 END) AS any_authoritative
    FROM {FACILITIES}
    WHERE source_urls IS NOT NULL AND LOWER(TRIM(source_urls)) NOT IN ('null','')
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_coordinates() -> dict:
    """Parse rate of the nested coordinates JSON, agreement with lat/lon DOUBLE."""
    sql = f"""
    WITH parsed AS (
      SELECT
        coordinates,
        latitude,
        longitude,
        TRY_CAST(FROM_JSON(coordinates, 'struct<coordinates:array<double>>') AS struct<coordinates:array<double>>) AS p
      FROM {FACILITIES}
    )
    SELECT
      COUNT(*) AS total,
      SUM(CASE WHEN coordinates IS NOT NULL AND LOWER(TRIM(coordinates)) NOT IN ('null','') THEN 1 ELSE 0 END) AS coord_present,
      SUM(CASE WHEN p IS NOT NULL THEN 1 ELSE 0 END) AS parses,
      SUM(CASE WHEN p IS NOT NULL AND p.coordinates[1] = latitude AND p.coordinates[0] = longitude THEN 1 ELSE 0 END) AS agrees_with_double_cols
    FROM parsed
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_cross_contamination() -> dict:
    """Detect URLs/JSON/long content in fields that should be short tokens."""
    sql = f"""
    SELECT
      SUM(CASE WHEN facilityTypeId LIKE 'http%' OR facilityTypeId LIKE '[%' OR LENGTH(facilityTypeId) > 30 THEN 1 ELSE 0 END) AS facType_corrupted,
      SUM(CASE WHEN operatorTypeId LIKE 'http%' OR operatorTypeId LIKE '[%' OR LENGTH(operatorTypeId) > 30 THEN 1 ELSE 0 END) AS opType_corrupted,
      SUM(CASE WHEN unique_id NOT RLIKE '^[0-9a-f-]{{30,40}}$' AND unique_id IS NOT NULL THEN 1 ELSE 0 END) AS unique_id_nonuuid,
      SUM(CASE WHEN name LIKE '[%' OR name LIKE '{{%' THEN 1 ELSE 0 END) AS name_jsonlike,
      SUM(CASE WHEN address_line1 LIKE 'http%' THEN 1 ELSE 0 END) AS addr1_url,
      SUM(CASE WHEN address_zipOrPostcode NOT RLIKE '^[0-9]{{6}}$'
                AND address_zipOrPostcode IS NOT NULL
                AND LOWER(TRIM(address_zipOrPostcode)) NOT IN ('null','') THEN 1 ELSE 0 END) AS pin_nonconforming
    FROM {FACILITIES}
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_yearestablished_quality() -> dict:
    sql = f"""
    SELECT
      COUNT(*) AS total,
      SUM(CASE WHEN yearEstablished IS NOT NULL AND LOWER(TRIM(yearEstablished)) NOT IN ('null','') THEN 1 ELSE 0 END) AS present,
      SUM(CASE WHEN TRY_CAST(yearEstablished AS INT) IS NOT NULL THEN 1 ELSE 0 END) AS parses_int,
      SUM(CASE WHEN TRY_CAST(yearEstablished AS INT) BETWEEN 1850 AND 2026 THEN 1 ELSE 0 END) AS in_plausible_range,
      SUM(CASE WHEN TRY_CAST(yearEstablished AS INT) > 2026 THEN 1 ELSE 0 END) AS future_dated,
      SUM(CASE WHEN TRY_CAST(yearEstablished AS INT) < 1850 THEN 1 ELSE 0 END) AS too_old,
      MIN(TRY_CAST(yearEstablished AS INT)) AS min_year,
      MAX(TRY_CAST(yearEstablished AS INT)) AS max_year
    FROM {FACILITIES}
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_recency_format() -> dict:
    sql = f"""
    SELECT
      SUM(CASE WHEN recency_of_page_update RLIKE '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$' THEN 1 ELSE 0 END) AS iso_date,
      SUM(CASE WHEN recency_of_page_update IS NOT NULL
                AND LOWER(TRIM(recency_of_page_update)) NOT IN ('null','')
                AND NOT (recency_of_page_update RLIKE '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$') THEN 1 ELSE 0 END) AS other_format
    FROM {FACILITIES}
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_capacity_anomalies() -> dict:
    sql = f"""
    SELECT
      SUM(CASE WHEN TRY_CAST(capacity AS INT) IS NOT NULL THEN 1 ELSE 0 END) AS parses_int,
      SUM(CASE WHEN capacity IS NOT NULL
                AND LOWER(TRIM(capacity)) NOT IN ('null','')
                AND TRY_CAST(capacity AS INT) IS NULL THEN 1 ELSE 0 END) AS present_unparseable,
      SUM(CASE WHEN TRY_CAST(capacity AS INT) = 0 THEN 1 ELSE 0 END) AS zero,
      SUM(CASE WHEN TRY_CAST(capacity AS INT) >= 200 AND TRY_CAST(numberDoctors AS INT) BETWEEN 1 AND 3 THEN 1 ELSE 0 END) AS consistency_flag,
      MAX(TRY_CAST(capacity AS INT)) AS max_capacity,
      PERCENTILE(TRY_CAST(capacity AS INT), 0.5) AS median_capacity
    FROM {FACILITIES}
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def sample_rows(limit: int = 100) -> dict:
    """Pull 100 sample rows. Skew toward populated rows for usefulness."""
    sql = f"""
    SELECT * FROM {FACILITIES}
    WHERE name IS NOT NULL AND name != 'null'
      AND capability IS NOT NULL AND capability != 'null'
      AND length(capability) > 50
    ORDER BY RAND(42) LIMIT {limit}
    """
    cols, rows = run_sql(sql)
    return {"columns": cols, "row_count": len(rows), "rows": rows}


# ---------- pincode + nfhs structural checks ----------

def profile_pincode_lat_lon() -> dict:
    sql = f"""
    SELECT
      SUM(CASE WHEN latitude = 'NA' OR longitude = 'NA' THEN 1 ELSE 0 END) AS na_marker,
      SUM(CASE WHEN TRY_CAST(latitude AS DOUBLE) IS NOT NULL AND TRY_CAST(longitude AS DOUBLE) IS NOT NULL THEN 1 ELSE 0 END) AS both_parse,
      MIN(TRY_CAST(latitude AS DOUBLE)) AS min_lat,
      MAX(TRY_CAST(latitude AS DOUBLE)) AS max_lat,
      MIN(TRY_CAST(longitude AS DOUBLE)) AS min_lon,
      MAX(TRY_CAST(longitude AS DOUBLE)) AS max_lon
    FROM {PINCODE}
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_pincode_district_state() -> dict:
    sql = f"""
    SELECT
      COUNT(DISTINCT pincode) AS distinct_pincodes,
      COUNT(DISTINCT TRIM(district)) AS distinct_districts,
      COUNT(DISTINCT TRIM(statename)) AS distinct_states,
      SUM(CASE WHEN district != TRIM(district) THEN 1 ELSE 0 END) AS district_with_padding,
      SUM(CASE WHEN statename != TRIM(statename) THEN 1 ELSE 0 END) AS state_with_padding
    FROM {PINCODE}
    """
    cols, rows = run_sql(sql)
    return dict(zip(cols, rows[0]))


def profile_nfhs_string_columns() -> dict:
    """How many NFHS columns are STRING but should be numeric? Star/paren rates."""
    cols_, rows = run_sql(f"DESCRIBE TABLE {NFHS}")
    schema = []
    for r in rows:
        if not r[0] or r[0].startswith("#"):
            break
        schema.append((r[0], r[1]))

    string_cols = [c for c, t in schema if t == "string"]
    double_cols = [c for c, t in schema if t == "double"]

    # Aggregate over all string-typed indicator columns
    if not string_cols:
        return {"string_cols": 0, "double_cols": len(double_cols)}

    parts = []
    for c in string_cols:
        parts += [
            f"SUM(CASE WHEN TRIM(`{c}`) = '*' THEN 1 ELSE 0 END) AS `{c}__star`",
            f"SUM(CASE WHEN `{c}` LIKE '%(%' THEN 1 ELSE 0 END) AS `{c}__paren`",
        ]
    sql = f"SELECT {', '.join(parts)} FROM {NFHS}"
    out_cols, out_rows = run_sql(sql)

    star_total = 0
    paren_total = 0
    high_supp_cols: list[tuple[str, int]] = []
    for i, name in enumerate(out_cols):
        col, metric = name.rsplit("__", 1)
        v = int(out_rows[0][i] or 0)
        if metric == "star":
            star_total += v
            if v >= 100:
                high_supp_cols.append((col, v))
        else:
            paren_total += v

    high_supp_cols.sort(key=lambda x: -x[1])
    return {
        "string_cols": len(string_cols),
        "double_cols": len(double_cols),
        "total_star_cells": star_total,
        "total_paren_cells": paren_total,
        "high_suppression_cols": high_supp_cols[:15],
    }


# ---------- main ----------

def main():
    findings: dict = {}

    print("Profiling JSON-array string columns…", flush=True)
    json_arr: dict = {}
    for c in JSON_ARRAY_STRING_COLS:
        print(f"  {c}", flush=True)
        prof = profile_json_array_string(c)
        try:
            top = profile_top_elements(c, limit=15)
        except Exception as e:
            top = [{"error": str(e)[:200]}]
        json_arr[c] = {"shape": prof, "top_elements": top}
    findings["json_array_string_cols"] = json_arr

    print("Resolving source_ids format…", flush=True)
    findings["source_ids_format"] = profile_source_ids_format()
    findings["source_ids_size_dist"] = profile_source_ids_size_distribution()

    print("Profiling source_urls domains…", flush=True)
    findings["source_urls_top_domains"] = profile_source_urls_domains(limit=30)
    findings["source_urls_distinct_domain_dist"] = profile_source_urls_distinct_domain_dist()
    findings["authoritative_sources"] = profile_authoritative_sources()

    print("Profiling coordinates JSON…", flush=True)
    findings["coordinates"] = profile_coordinates()

    print("Cross-contamination scan…", flush=True)
    findings["cross_contamination"] = profile_cross_contamination()
    findings["yearEstablished_quality"] = profile_yearestablished_quality()
    findings["recency_format"] = profile_recency_format()
    findings["capacity_anomalies"] = profile_capacity_anomalies()

    print("Pincode + NFHS structural…", flush=True)
    findings["pincode_lat_lon"] = profile_pincode_lat_lon()
    findings["pincode_dist_state"] = profile_pincode_district_state()
    findings["nfhs_string_cols"] = profile_nfhs_string_columns()

    print("Sampling 100 rows…", flush=True)
    findings["sample_rows"] = sample_rows(limit=100)

    OUT.write_text(json.dumps(findings, indent=2, default=str))
    print(f"\nWrote {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
