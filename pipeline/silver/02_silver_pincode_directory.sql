-- Silver: Deduplicated pincode → district lookup
-- Source: databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.india_post_pincode_directory
-- Output: workspace.facilitylens.silver_pincode_directory
--
-- Cleaning applied:
--   1. Deduplicate to 1 row per pincode (FIRST district wins)
--   2. TRIM all text fields
--   3. Cast pincode to STRING (source is BIGINT)
--   4. Expose n_districts_for_pincode (drives geo_confidence downstream)
--   5. Normalize state name to match NFHS-5 conventions (5-row mapping)

CREATE OR REPLACE TABLE workspace.facilitylens.silver_pincode_directory AS
SELECT
  CAST(pincode AS STRING) AS pincode,
  UPPER(TRIM(FIRST(district))) AS district,
  UPPER(TRIM(FIRST(statename))) AS statename,
  -- State normalized to NFHS-5 naming convention
  CASE UPPER(TRIM(FIRST(statename)))
    WHEN 'MAHARASHTRA' THEN 'MAHARASTRA'
    WHEN 'DELHI' THEN 'NCT OF DELHI'
    WHEN 'JAMMU AND KASHMIR' THEN 'JAMMU & KASHMIR'
    WHEN 'ANDAMAN AND NICOBAR ISLANDS' THEN 'ANDAMAN & NICOBAR ISLANDS'
    WHEN 'THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU' THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
    ELSE UPPER(TRIM(FIRST(statename)))
  END AS statename_nfhs,
  COUNT(DISTINCT TRIM(district)) AS n_districts_for_pincode
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.india_post_pincode_directory
GROUP BY pincode;
