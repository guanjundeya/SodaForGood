-- C3: Gold — trust_scores
-- Owner: DS1
-- Inputs: source facilities (raw text fields), facilities_enriched
-- Output: workspace.facilitylens.trust_scores
-- Available: +2.5h
--
-- Formula (canonical, see CLAUDE.md):
--   100 * GREATEST(0,
--       0.25 * domain_diversity_score
--     + 0.20 * completeness_score
--     + 0.20 * claim_specificity_score
--     + 0.15 * digital_activity_score
--     + 0.10 * source_count_score
--     + 0.05 * text_quality_score
--     + 0.05 * cluster_score
--     - (0.15 IF consistency_flag ELSE 0)
--   )

-- Pre-step: claim tier classification (run once, cache)
CREATE OR REPLACE TABLE workspace.facilitylens.claim_tiers AS
SELECT
  unique_id,
  ai_classify(
    CONCAT(
      'capability: ', COALESCE(NULLIF(capability, 'null'), ''),
      ' procedure: ', COALESCE(NULLIF(procedure,  'null'), '')
    ),
    ARRAY('general_only', 'basic_specialty', 'advanced_specialty', 'surgical_center')
  ) AS claim_tier
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities;

-- Final trust_scores write
CREATE OR REPLACE TABLE workspace.facilitylens.trust_scores AS
WITH cluster_sizes AS (
  SELECT cluster_id, COUNT(*) AS cluster_size
  FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities
  WHERE cluster_id IS NOT NULL AND cluster_id != 'null'
  GROUP BY cluster_id
),
subscores AS (
  SELECT
    f.unique_id AS facility_id,

    -- source counts
    SIZE(SPLIT(COALESCE(NULLIF(f.source_ids, 'null'), ''), ',')) AS n_sources_raw,

    -- domain diversity from source_urls (regex extract host from each URL)
    SIZE(ARRAY_DISTINCT(
      FILTER(
        TRANSFORM(
          FILTER(
            SPLIT(REGEXP_REPLACE(COALESCE(NULLIF(f.source_urls, 'null'), ''), '[\\[\\]"]', ''), ','),
            x -> x != ''
          ),
          u -> REGEXP_EXTRACT(u, '://([^/]+)', 1)
        ),
        h -> h IS NOT NULL AND h != ''
      )
    )) AS n_distinct_domains,

    -- completeness: 5 key fields
    (CASE WHEN f.numberDoctors NOT IN ('null','0','') AND f.numberDoctors IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN f.capacity      NOT IN ('null','0','') AND f.capacity      IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN f.yearEstablished NOT IN ('null','')   AND f.yearEstablished IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN f.latitude IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN f.address_zipOrPostcode NOT IN ('null','') AND f.address_zipOrPostcode IS NOT NULL THEN 1 ELSE 0 END
    ) AS n_fields_populated,

    -- digital activity
    CASE
      WHEN f.recency_of_page_update NOT IN ('null','') AND f.recency_of_page_update IS NOT NULL
       AND TRY_CAST(NULLIF(f.distinct_social_media_presence_count, 'null') AS INT) > 0 THEN 0.9
      WHEN f.recency_of_page_update NOT IN ('null','') AND f.recency_of_page_update IS NOT NULL THEN 0.5
      ELSE 0.1
    END AS digital_activity_score,

    -- claim specificity (mapped from ai_classify label)
    CASE ct.claim_tier
      WHEN 'general_only'        THEN 0.2
      WHEN 'basic_specialty'     THEN 0.5
      WHEN 'advanced_specialty'  THEN 0.8
      WHEN 'surgical_center'     THEN 1.0
      ELSE 0.2
    END AS claim_specificity_score,

    -- text quality
    CASE
      WHEN LENGTH(COALESCE(NULLIF(f.description, 'null'), '')) > 50
       AND f.procedure  NOT IN ('null','[]','[""]','')
       AND f.capability NOT IN ('null','[]','[""]','') THEN 1.0
      WHEN LENGTH(COALESCE(NULLIF(f.description, 'null'), '')) > 20 THEN 0.5
      ELSE 0.1
    END AS text_quality_score,

    -- cluster score (5% weight; 99% singletons → mostly 0)
    CASE
      WHEN cs.cluster_size > 10 THEN 1.0
      WHEN cs.cluster_size > 1  THEN 0.5
      ELSE 0.0
    END AS cluster_score,

    -- consistency flag
    CASE
      WHEN TRY_CAST(NULLIF(f.capacity,      'null') AS INT) > 200
       AND TRY_CAST(NULLIF(f.numberDoctors, 'null') AS INT) BETWEEN 1 AND 3 THEN TRUE
      ELSE FALSE
    END AS consistency_flag

  FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities f
  LEFT JOIN cluster_sizes cs ON f.cluster_id = cs.cluster_id
  LEFT JOIN workspace.facilitylens.claim_tiers ct ON f.unique_id = ct.unique_id
)
SELECT
  facility_id,

  -- weighted overall_score, scaled 0–100
  100.0 * GREATEST(0,
      0.25 * LEAST(n_distinct_domains / 15.0, 1.0)
    + 0.20 * (n_fields_populated / 5.0)
    + 0.20 * claim_specificity_score
    + 0.15 * digital_activity_score
    + 0.10 * LEAST(n_sources_raw / 50.0, 1.0)
    + 0.05 * text_quality_score
    + 0.05 * cluster_score
    - CASE WHEN consistency_flag THEN 0.15 ELSE 0 END
  ) AS overall_score,

  LEAST(n_sources_raw / 50.0, 1.0)         AS source_count_score,
  LEAST(n_distinct_domains / 15.0, 1.0)    AS domain_diversity_score,
  (n_fields_populated / 5.0)               AS completeness_score,
  digital_activity_score,
  claim_specificity_score,
  text_quality_score,
  cluster_score,
  consistency_flag,
  n_sources_raw                            AS n_sources,
  n_distinct_domains,
  n_fields_populated,
  CONCAT(
    'Sources: ', n_sources_raw,
    ' | Domains: ', n_distinct_domains,
    ' | Fields: ', n_fields_populated, '/5',
    CASE WHEN consistency_flag THEN ' | ⚠ Capacity/doctor mismatch' ELSE '' END
  ) AS evidence_summary,
  current_timestamp() AS last_computed
FROM subscores;
