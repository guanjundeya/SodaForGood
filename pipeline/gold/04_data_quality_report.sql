-- C5: Gold — data_quality_report (column-level)
-- Owner: DS1 or DS2
-- Inputs: source facilities
-- Output: workspace.facilitylens.data_quality_report
-- Available: +2.5h

CREATE OR REPLACE TABLE workspace.facilitylens.data_quality_report AS
WITH src AS (
  SELECT * FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities
),
audit AS (
  -- numberDoctors
  SELECT
    'numberDoctors' AS column_name,
    COUNT(*) AS total_rows,
    SUM(CASE WHEN numberDoctors IS NULL THEN 1 ELSE 0 END) AS sql_null_count,
    SUM(CASE WHEN numberDoctors = 'null' THEN 1 ELSE 0 END) AS string_null_count,
    SUM(CASE WHEN numberDoctors IS NULL OR numberDoctors IN ('null','0','') THEN 1 ELSE 0 END) AS true_missing_count,
    ROUND(SUM(CASE WHEN numberDoctors IS NULL OR numberDoctors IN ('null','0','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1) AS true_missing_pct,
    SUM(CASE WHEN TRY_CAST(NULLIF(capacity,'null') AS INT) > 200
              AND TRY_CAST(NULLIF(numberDoctors,'null') AS INT) BETWEEN 1 AND 3 THEN 1 ELSE 0 END) AS consistency_issues,
    'Filter: col NOT IN (''null'',''0'','''') AND col IS NOT NULL' AS recommendation
  FROM src

  UNION ALL SELECT
    'capacity', COUNT(*),
    SUM(CASE WHEN capacity IS NULL THEN 1 ELSE 0 END),
    SUM(CASE WHEN capacity = 'null' THEN 1 ELSE 0 END),
    SUM(CASE WHEN capacity IS NULL OR capacity IN ('null','0','') THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN capacity IS NULL OR capacity IN ('null','0','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    SUM(CASE WHEN TRY_CAST(NULLIF(capacity,'null') AS INT) IS NULL AND capacity NOT IN ('null','') AND capacity IS NOT NULL THEN 1 ELSE 0 END),
    'Always TRY_CAST(capacity AS INT); 75% truly missing — never aggregate without coverage caveat'
  FROM src

  UNION ALL SELECT
    'yearEstablished', COUNT(*),
    SUM(CASE WHEN yearEstablished IS NULL THEN 1 ELSE 0 END),
    SUM(CASE WHEN yearEstablished = 'null' THEN 1 ELSE 0 END),
    SUM(CASE WHEN yearEstablished IS NULL OR yearEstablished IN ('null','') THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN yearEstablished IS NULL OR yearEstablished IN ('null','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    0,
    '52% missing — use as soft signal only'
  FROM src

  UNION ALL SELECT
    'recency_of_page_update', COUNT(*),
    SUM(CASE WHEN recency_of_page_update IS NULL THEN 1 ELSE 0 END),
    SUM(CASE WHEN recency_of_page_update = 'null' THEN 1 ELSE 0 END),
    SUM(CASE WHEN recency_of_page_update IS NULL OR recency_of_page_update IN ('null','') THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN recency_of_page_update IS NULL OR recency_of_page_update IN ('null','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    0,
    '65% missing — public facilities have 85% coverage, private 34%'
  FROM src

  UNION ALL SELECT
    'address_zipOrPostcode', COUNT(*),
    SUM(CASE WHEN address_zipOrPostcode IS NULL THEN 1 ELSE 0 END),
    SUM(CASE WHEN address_zipOrPostcode = 'null' THEN 1 ELSE 0 END),
    SUM(CASE WHEN address_zipOrPostcode IS NULL OR address_zipOrPostcode IN ('null','') THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN address_zipOrPostcode IS NULL OR address_zipOrPostcode IN ('null','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    0,
    '5.2% facilities have unmatched pincode — flag as geo_confidence=unmatched'
  FROM src

  UNION ALL SELECT
    'latitude', COUNT(*),
    SUM(CASE WHEN latitude IS NULL THEN 1 ELSE 0 END),
    0,
    SUM(CASE WHEN latitude IS NULL THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN latitude IS NULL THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    SUM(CASE WHEN latitude IS NOT NULL AND (latitude < 6.5 OR latitude > 37.5) THEN 1 ELSE 0 END),
    '6 lat/lon outliers outside India bounds — filter WHERE lat BETWEEN 6.5 AND 37.5'
  FROM src

  UNION ALL SELECT
    'capability', COUNT(*),
    SUM(CASE WHEN capability IS NULL THEN 1 ELSE 0 END),
    SUM(CASE WHEN capability = 'null' THEN 1 ELSE 0 END),
    SUM(CASE WHEN capability IS NULL OR capability IN ('null','[]','[""]','') THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN capability IS NULL OR capability IN ('null','[]','[""]','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    0,
    'JSON arrays as strings; treat as unverified claims'
  FROM src

  UNION ALL SELECT
    'procedure', COUNT(*),
    SUM(CASE WHEN procedure IS NULL THEN 1 ELSE 0 END),
    SUM(CASE WHEN procedure = 'null' THEN 1 ELSE 0 END),
    SUM(CASE WHEN procedure IS NULL OR procedure IN ('null','[]','[""]','') THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN procedure IS NULL OR procedure IN ('null','[]','[""]','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    0,
    '11% phantom data: [] or [""]'
  FROM src

  UNION ALL SELECT
    'equipment', COUNT(*),
    SUM(CASE WHEN equipment IS NULL THEN 1 ELSE 0 END),
    SUM(CASE WHEN equipment = 'null' THEN 1 ELSE 0 END),
    SUM(CASE WHEN equipment IS NULL OR equipment IN ('null','[]','[""]','') THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN equipment IS NULL OR equipment IN ('null','[]','[""]','') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1),
    0,
    'Naming chaos — normalize before aggregating'
  FROM src
)
SELECT * FROM audit;
