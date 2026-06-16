-- Gold: District desert scores
-- Sources: facilities_enriched (already has health data), trust_scores, silver_nfhs_health
-- Output: workspace.facilitylens.district_desert_scores
--
-- desert_score = health_burden_index - facility_supply_index (range -1..+1)
-- desert_tier per ADR-003
--
-- Uses silver_nfhs_health as the district roster (LEFT JOIN ensures all NFHS districts
-- appear even if they have zero facilities), and aggregates from facilities_enriched
-- which already has the resolved district join.

CREATE OR REPLACE TABLE workspace.facilitylens.district_desert_scores AS
WITH district_facilities AS (
  SELECT
    fe.resolved_district AS district_key,
    fe.resolved_state_nfhs AS state_key,
    COUNT(*) AS facility_count,
    AVG(ts.overall_score) AS avg_trust_score
  FROM workspace.facilitylens.facilities_enriched fe
  LEFT JOIN workspace.facilitylens.trust_scores ts ON fe.unique_id = ts.facility_id
  WHERE fe.geo_confidence != 'unmatched'
    AND fe.resolved_district IS NOT NULL
    AND fe.suspected_duplicate = FALSE
  GROUP BY fe.resolved_district, fe.resolved_state_nfhs
)
SELECT
  n.district_name,
  n.state_ut,
  COALESCE(df.facility_count, 0) AS facility_count,
  COALESCE(df.avg_trust_score, 0) AS avg_trust_score,
  n.health_burden_index,
  LEAST(COALESCE(df.facility_count, 0) / 20.0, 1.0) AS facility_supply_index,
  n.health_burden_index - LEAST(COALESCE(df.facility_count, 0) / 20.0, 1.0) AS desert_score,
  CASE
    WHEN df.facility_count IS NULL OR df.facility_count = 0
      THEN 'Data Gap'
    WHEN df.facility_count <= 2 AND n.health_burden_index >= 0.30
      THEN 'Likely Desert'
    WHEN df.avg_trust_score < 40 AND n.health_burden_index >= 0.30
      THEN 'Confirmed Desert'
    ELSE 'Adequate'
  END AS desert_tier
FROM workspace.facilitylens.silver_nfhs_health n
LEFT JOIN district_facilities df
  ON n.district_name = df.district_key
  AND n.state_ut = df.state_key;
