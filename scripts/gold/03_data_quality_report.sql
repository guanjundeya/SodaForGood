-- Gold §4 — T4 data_quality_report. ~9 rows ordered for the demo.
-- Numbers are computed against bronze (the audit subject), not silver — silver
-- already cleaned them out. The "true_missing_count" column counts the union
-- of SQL NULL and the literal string 'null'.

CREATE OR REPLACE TABLE workspace.facilitylens_gold.data_quality_report AS
WITH bronze AS (
  SELECT * FROM workspace.facilitylens_bronze.facilities
),
total AS (
  SELECT COUNT(*) AS total_rows FROM bronze
)
SELECT 'capacity' AS column_name,
  total_rows,
  CAST(SUM(CASE WHEN capacity IS NULL                           THEN 1 ELSE 0 END) AS INT) AS sql_null_count,
  CAST(SUM(CASE WHEN capacity = 'null'                          THEN 1 ELSE 0 END) AS INT) AS string_null_count,
  CAST(SUM(CASE WHEN capacity IS NULL OR LOWER(TRIM(capacity)) IN ('null','') THEN 1 ELSE 0 END) AS INT) AS true_missing_count,
  ROUND(100.0 * SUM(CASE WHEN capacity IS NULL OR LOWER(TRIM(capacity)) IN ('null','') THEN 1 ELSE 0 END) / total_rows, 1) AS true_missing_pct,
  0 AS consistency_issues,
  'Use only when present. Do not infer 0.' AS recommendation
FROM bronze, total GROUP BY total_rows

UNION ALL
SELECT 'numberDoctors',
  total_rows,
  CAST(SUM(CASE WHEN numberDoctors IS NULL THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN numberDoctors = 'null' THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN numberDoctors IS NULL OR LOWER(TRIM(numberDoctors)) IN ('null','') THEN 1 ELSE 0 END) AS INT),
  ROUND(100.0 * SUM(CASE WHEN numberDoctors IS NULL OR LOWER(TRIM(numberDoctors)) IN ('null','') THEN 1 ELSE 0 END) / total_rows, 1),
  (SELECT CAST(COUNT(*) AS INT) FROM workspace.facilitylens_silver.facilities_enriched WHERE consistency_flag),
  '`1` is often a pipeline default for large hospitals.'
FROM bronze, total GROUP BY total_rows

UNION ALL
SELECT 'yearEstablished',
  total_rows,
  CAST(SUM(CASE WHEN yearEstablished IS NULL THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN yearEstablished = 'null' THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN yearEstablished IS NULL OR LOWER(TRIM(yearEstablished)) IN ('null','') THEN 1 ELSE 0 END) AS INT),
  ROUND(100.0 * SUM(CASE WHEN yearEstablished IS NULL OR LOWER(TRIM(yearEstablished)) IN ('null','') THEN 1 ELSE 0 END) / total_rows, 1),
  0,
  'Treat as digital-presence context, not primary attribute.'
FROM bronze, total GROUP BY total_rows

UNION ALL
SELECT 'recency_of_page_update',
  total_rows,
  CAST(SUM(CASE WHEN recency_of_page_update IS NULL THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN recency_of_page_update = 'null' THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN recency_of_page_update IS NULL OR LOWER(TRIM(recency_of_page_update)) IN ('null','') THEN 1 ELSE 0 END) AS INT),
  ROUND(100.0 * SUM(CASE WHEN recency_of_page_update IS NULL OR LOWER(TRIM(recency_of_page_update)) IN ('null','') THEN 1 ELSE 0 END) / total_rows, 1),
  0,
  'Strong freshness signal when present (85% on public, 34% private).'
FROM bronze, total GROUP BY total_rows

UNION ALL
-- Phantom procedure: literal '[]' / '[""]' / equivalents
SELECT 'procedure (phantom)',
  total_rows,
  CAST(SUM(CASE WHEN procedure IS NULL THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN procedure = 'null' THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN procedure IS NULL
              OR LOWER(TRIM(procedure)) IN ('null','','[]','[""]','[\"\"]')
              OR SIZE(COALESCE(TRY_CAST(FROM_JSON(procedure, 'array<string>') AS array<string>), array())) = 0
              OR NOT EXISTS(COALESCE(TRY_CAST(FROM_JSON(procedure, 'array<string>') AS array<string>), array()), x -> x IS NOT NULL AND TRIM(x) != '')
            THEN 1 ELSE 0 END) AS INT),
  ROUND(100.0 * SUM(CASE WHEN procedure IS NULL
              OR LOWER(TRIM(procedure)) IN ('null','','[]','[""]','[\"\"]')
              OR SIZE(COALESCE(TRY_CAST(FROM_JSON(procedure, 'array<string>') AS array<string>), array())) = 0
              OR NOT EXISTS(COALESCE(TRY_CAST(FROM_JSON(procedure, 'array<string>') AS array<string>), array()), x -> x IS NOT NULL AND TRIM(x) != '')
            THEN 1 ELSE 0 END) / total_rows, 1),
  0,
  'Don''t render an empty Procedures section in the UI.'
FROM bronze, total GROUP BY total_rows

UNION ALL
-- Phantom equipment (broad def: [], [""], ["",""], [null])
SELECT 'equipment (phantom)',
  total_rows,
  CAST(SUM(CASE WHEN equipment IS NULL THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN equipment = 'null' THEN 1 ELSE 0 END) AS INT),
  CAST(SUM(CASE WHEN equipment IS NULL
              OR LOWER(TRIM(equipment)) IN ('null','','[]','[""]','[\"\"]')
              OR SIZE(COALESCE(TRY_CAST(FROM_JSON(equipment, 'array<string>') AS array<string>), array())) = 0
              OR NOT EXISTS(COALESCE(TRY_CAST(FROM_JSON(equipment, 'array<string>') AS array<string>), array()), x -> x IS NOT NULL AND TRIM(x) != '')
            THEN 1 ELSE 0 END) AS INT),
  ROUND(100.0 * SUM(CASE WHEN equipment IS NULL
              OR LOWER(TRIM(equipment)) IN ('null','','[]','[""]','[\"\"]')
              OR SIZE(COALESCE(TRY_CAST(FROM_JSON(equipment, 'array<string>') AS array<string>), array())) = 0
              OR NOT EXISTS(COALESCE(TRY_CAST(FROM_JSON(equipment, 'array<string>') AS array<string>), array()), x -> x IS NOT NULL AND TRIM(x) != '')
            THEN 1 ELSE 0 END) / total_rows, 1),
  0,
  'Filter empty arrays before display or scoring.'
FROM bronze, total GROUP BY total_rows

UNION ALL
-- Geo resolution row — counts come from silver
SELECT 'geo_resolution',
  CAST((SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched) AS INT),
  0, 0,
  CAST((SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched WHERE geo_confidence = 'unmatched') AS INT),
  ROUND(100.0 * (SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched WHERE geo_confidence = 'unmatched')
              / (SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched), 1),
  CAST((SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched WHERE geo_confidence = 'ambiguous') AS INT),
  'Show geo_confidence badge on every facility row.'

UNION ALL
SELECT 'nfhs_district_attachment',
  CAST((SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched) AS INT),
  0, 0,
  CAST((SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched fe
        LEFT JOIN workspace.facilitylens_silver.nfhs_district nd
          ON UPPER(TRIM(fe.nfhs_district)) = UPPER(TRIM(nd.district_name))
         AND fe.nfhs_state = UPPER(TRIM(nd.state_ut))
        WHERE nd.district_name IS NULL) AS INT),
  ROUND(100.0 * (SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched fe
                 LEFT JOIN workspace.facilitylens_silver.nfhs_district nd
                   ON UPPER(TRIM(fe.nfhs_district)) = UPPER(TRIM(nd.district_name))
                  AND fe.nfhs_state = UPPER(TRIM(nd.state_ut))
                 WHERE nd.district_name IS NULL)
              / (SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched), 1),
  0,
  '~12% of facilities have no NFHS health row — surfaced as Data Gap in the desert tier.'

UNION ALL
SELECT 'junk_records',
  CAST((SELECT COUNT(*) FROM workspace.facilitylens_bronze.facilities) AS INT),
  0, 0,
  CAST(((SELECT COUNT(*) FROM workspace.facilitylens_bronze.facilities)
       - (SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched)) AS INT),
  ROUND(100.0 * ((SELECT COUNT(*) FROM workspace.facilitylens_bronze.facilities)
                - (SELECT COUNT(*) FROM workspace.facilitylens_silver.facilities_enriched))
              / (SELECT COUNT(*) FROM workspace.facilitylens_bronze.facilities), 1),
  0,
  'Excluded at silver. Reversible if a track wants to surface them.';
