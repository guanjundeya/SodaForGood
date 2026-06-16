-- Silver §4 — pincode -> district bridge (one row per pincode)
-- Source: workspace.facilitylens_bronze.india_post_pincode_directory (165,627 rows, ~19,192 pincodes)
-- Output: workspace.facilitylens_silver.pincode_district_lookup
-- Notes:
--   * 7.7% of pincodes map to 2+ districts. We materialize FIRST() and expose
--     n_districts_for_pincode so downstream can derive geo_confidence.
--   * Drops officename/officetype/delivery/circlename/regionname/divisionname/lat/lon — none feed downstream.

CREATE OR REPLACE TABLE workspace.facilitylens_silver.pincode_district_lookup AS
SELECT
  CAST(pincode AS STRING)              AS pincode,
  FIRST(TRIM(district))                AS district,
  FIRST(TRIM(statename))               AS pincode_state,
  COUNT(DISTINCT TRIM(district))       AS n_districts_for_pincode,
  COLLECT_SET(TRIM(district))          AS all_districts_for_transparency
FROM workspace.facilitylens_bronze.india_post_pincode_directory
WHERE pincode IS NOT NULL
GROUP BY CAST(pincode AS STRING);
