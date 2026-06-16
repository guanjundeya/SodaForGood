-- Gold §2 — T1 trust_scores. One row per facility.
-- Pure arithmetic over silver. Recompute when silver rebuilds.
--
-- Formula (§2.2):
--   100 * GREATEST(0, MIN(1.0,
--       0.40 * domain_diversity_score
--     + 0.25 * completeness_score
--     + 0.20 * text_specificity_score
--     + 0.10 * digital_activity_score
--     + 0.05 * authoritative_source_bonus
--   )) - (20 IF consistency_flag ELSE 0)
-- floored at 0, rounded to int.

CREATE OR REPLACE TABLE workspace.facilitylens_gold.trust_scores AS
WITH components AS (
  SELECT
    facility_pk,
    LEAST(n_distinct_domains / 15.0, 1.0)                                  AS domain_diversity_score,
    n_fields_populated_key / 5.0                                           AS completeness_score,
    CASE
      WHEN COALESCE(LENGTH(description), 0) > 50
       AND SIZE(capability_clean) > 3
       AND SIZE(procedure_clean)  > 2
      THEN 1.0 ELSE 0.0
    END                                                                    AS text_specificity_score,
    CASE
      WHEN recency_of_page_update IS NULL                                THEN 0.0
      WHEN recency_of_page_update >= DATE_SUB(CURRENT_DATE, 180)         THEN 1.0
      WHEN recency_of_page_update >= DATE_SUB(CURRENT_DATE, 730)         THEN 0.5
      ELSE 0.0
    END                                                                    AS recency_score,
    LEAST(COALESCE(distinct_social_media_presence_count, 0) / 5.0, 1.0)    AS social_score,
    CASE WHEN has_authoritative_source THEN 1.0 ELSE 0.0 END                AS authoritative_source_bonus,
    consistency_flag,
    n_sources, n_distinct_domains, n_fields_populated_key,
    has_authoritative_source
  FROM workspace.facilitylens_silver.facilities_enriched
),
scored AS (
  SELECT
    facility_pk,
    domain_diversity_score, completeness_score, text_specificity_score,
    (recency_score + social_score) / 2.0                                   AS digital_activity_score,
    authoritative_source_bonus, consistency_flag,
    n_sources, n_distinct_domains, n_fields_populated_key,
    has_authoritative_source,
    GREATEST(0, ROUND(
      100 * GREATEST(0, LEAST(1.0,
          0.40 * domain_diversity_score
        + 0.25 * completeness_score
        + 0.20 * text_specificity_score
        + 0.10 * (recency_score + social_score) / 2.0
        + 0.05 * authoritative_source_bonus
      )) - (CASE WHEN consistency_flag THEN 20 ELSE 0 END)
    ))                                                                     AS overall_score
  FROM components
)
SELECT
  facility_pk,
  overall_score,
  CASE
    WHEN overall_score >= 70 THEN 'Green'
    WHEN overall_score >= 40 THEN 'Amber'
    ELSE 'Red'
  END                                                                      AS band,
  domain_diversity_score, completeness_score, text_specificity_score,
  digital_activity_score, authoritative_source_bonus,
  consistency_flag, n_sources, n_distinct_domains, n_fields_populated_key,
  CONCAT(
    'Sources: ', n_sources, ' | Domains: ', n_distinct_domains,
    ' | Fields: ', n_fields_populated_key, '/5',
    CASE WHEN has_authoritative_source THEN ' | gov/academic source' ELSE '' END,
    CASE WHEN consistency_flag THEN ' | ⚠ Capacity/doctor mismatch' ELSE '' END
  )                                                                        AS evidence_summary,
  CURRENT_TIMESTAMP                                                         AS last_computed
FROM scored;
