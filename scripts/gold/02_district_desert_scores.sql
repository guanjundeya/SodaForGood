-- Gold §3 — T2 district_desert_scores. One row per (nfhs_district, nfhs_state).
-- Reads facilities_enriched × trust_scores × nfhs_district × district_population.
-- Depends on T1 (trust_scores must exist).
--
-- Grain: union of NFHS districts and facility districts. Districts with NFHS
-- but no facilities = "Data Gap (no facilities matched)" per §3.4 — load-bearing
-- for credibility ("crawl gap, not absence").

CREATE OR REPLACE TABLE workspace.facilitylens_gold.district_desert_scores AS
WITH facilities AS (
  SELECT
    fe.facility_pk,
    fe.facilityTypeId,
    fe.operatorTypeId,
    fe.specialty_tags,
    UPPER(TRIM(fe.nfhs_district)) AS d_key,
    fe.nfhs_state                 AS s_key,
    ts.overall_score
  FROM workspace.facilitylens_silver.facilities_enriched fe
  LEFT JOIN workspace.facilitylens_gold.trust_scores ts
    ON fe.facility_pk = ts.facility_pk
  WHERE fe.nfhs_district IS NOT NULL
),
fac_agg AS (
  SELECT
    d_key, s_key,
    COUNT(*)                                                                                 AS facility_count,
    COUNT(CASE WHEN facilityTypeId = 'hospital' THEN 1 END)                                   AS hospital_count,
    COUNT(CASE WHEN facilityTypeId = 'hospital' AND overall_score >= 40 THEN 1 END)           AS hospital_count_trusted,
    COUNT(CASE WHEN facilityTypeId = 'clinic'  THEN 1 END)                                    AS clinic_count,
    AVG(CASE WHEN facilityTypeId = 'hospital' THEN overall_score END)                         AS avg_trust_score,
    SUM(CASE WHEN facilityTypeId = 'hospital' AND operatorTypeId = 'public' THEN 1 ELSE 0 END)
      / NULLIF(COUNT(CASE WHEN facilityTypeId = 'hospital' THEN 1 END), 0)                    AS public_hospital_share,
    ARRAY_DISTINCT(FLATTEN(COLLECT_LIST(
      CASE WHEN facilityTypeId = 'hospital' AND overall_score >= 40 THEN specialty_tags ELSE array() END
    )))                                                                                       AS specialty_tags_present
  FROM facilities
  GROUP BY d_key, s_key
),
nfhs AS (
  SELECT
    UPPER(TRIM(district_name)) AS d_key,
    UPPER(TRIM(state_ut))      AS s_key,
    AVG(
      (anaemia_pct          / 100.0
     + diabetes_pct         / 100.0
     + hypertension_pct     / 100.0
     + (1.0 - institutional_birth_pct / 100.0)
     + fp_unmet_pct         / 100.0
     + (1.0 - cervical_screen_pct / 100.0)) / 6.0
    ) AS health_burden_index
  FROM workspace.facilitylens_silver.nfhs_district
  GROUP BY UPPER(TRIM(district_name)), UPPER(TRIM(state_ut))
),
census AS (
  SELECT
    UPPER(TRIM(COALESCE(m.nfhs_district, dp.district))) AS d_key,
    COALESCE(
      m.nfhs_state,
      CASE UPPER(TRIM(dp.state))
        WHEN 'ORISSA'                       THEN 'ODISHA'
        WHEN 'DELHI'                         THEN 'NCT OF DELHI'
        WHEN 'MAHARASHTRA'                  THEN 'MAHARASTRA'
        WHEN 'JAMMU AND KASHMIR'            THEN 'JAMMU & KASHMIR'
        WHEN 'ANDAMAN AND NICOBAR ISLANDS'  THEN 'ANDAMAN & NICOBAR ISLANDS'
        WHEN 'DADRA AND NAGAR HAVELI'       THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
        WHEN 'DAMAN AND DIU'                 THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
        ELSE UPPER(TRIM(dp.state))
      END
    ) AS s_key,
    SUM(dp.population_2011) AS population_2011
  FROM workspace.facilitylens_silver.district_population dp
  LEFT JOIN workspace.facilitylens_silver.census_district_mapping m
    ON dp.district = m.census_district AND UPPER(TRIM(dp.state)) = UPPER(TRIM(m.census_state))
  GROUP BY 1, 2
),
all_keys AS (
  SELECT d_key, s_key FROM nfhs
  UNION
  SELECT d_key, s_key FROM fac_agg
),
joined AS (
  SELECT
    k.d_key                                          AS nfhs_district,
    k.s_key                                          AS nfhs_state,
    c.population_2011,
    COALESCE(fa.facility_count, 0)                   AS facility_count,
    COALESCE(fa.hospital_count, 0)                   AS hospital_count,
    COALESCE(fa.hospital_count_trusted, 0)           AS hospital_count_trusted,
    COALESCE(fa.clinic_count, 0)                     AS clinic_count,
    CASE
      WHEN c.population_2011 IS NULL OR c.population_2011 = 0 THEN NULL
      ELSE COALESCE(fa.hospital_count_trusted, 0) * 100000.0 / c.population_2011
    END                                              AS hospitals_per_100k,
    fa.avg_trust_score,
    fa.public_hospital_share,
    n.health_burden_index,
    fa.specialty_tags_present
  FROM all_keys k
  LEFT JOIN fac_agg fa ON k.d_key = fa.d_key AND k.s_key = fa.s_key
  LEFT JOIN nfhs    n  ON k.d_key = n.d_key  AND k.s_key = n.s_key
  LEFT JOIN census  c  ON k.d_key = c.d_key  AND k.s_key = c.s_key
),
burden_p75 AS (
  SELECT percentile_approx(health_burden_index, 0.75) AS p75
  FROM joined WHERE health_burden_index IS NOT NULL
),
taxonomy AS (
  SELECT COLLECT_LIST(bucket) AS all_buckets FROM workspace.facilitylens_silver.specialty_taxonomy
),
scored AS (
  SELECT
    j.*,
    LEAST(COALESCE(j.hospitals_per_100k, 0) / 5.0, 1.0)                       AS hospital_supply_index,
    j.health_burden_index - LEAST(COALESCE(j.hospitals_per_100k, 0) / 5.0, 1.0) AS desert_score,
    bp.p75                                                                    AS burden_p75_threshold,
    t.all_buckets
  FROM joined j
  CROSS JOIN burden_p75 bp
  CROSS JOIN taxonomy   t
)
SELECT
  nfhs_district,
  nfhs_state,
  population_2011,
  facility_count,
  hospital_count,
  hospital_count_trusted,
  clinic_count,
  hospitals_per_100k,
  avg_trust_score,
  public_hospital_share,
  health_burden_index,
  hospital_supply_index,
  desert_score,
  CASE
    -- Real Data Gap: nothing crawled, or no health row to score against. These are honest grey.
    WHEN facility_count = 0          THEN 'Data Gap'
    WHEN health_burden_index IS NULL THEN 'Data Gap'
    -- Actionable desert tiers come BEFORE the population check so a high-burden
    -- district with missing Census 2011 (e.g. ARARIA, BIHAR) still surfaces — the
    -- tier rule uses raw hospital_count_trusted, not hospitals_per_100k. UI shows
    -- '—' for the per-100k cell when population_2011 is NULL.
    WHEN hospital_count_trusted >= 1 AND avg_trust_score < 40
     AND health_burden_index >= burden_p75_threshold                                       THEN 'Confirmed Desert'
    WHEN hospital_count_trusted BETWEEN 0 AND 2
     AND health_burden_index >= burden_p75_threshold                                       THEN 'Likely Desert'
    -- Population-only Data Gap: low-burden districts without pop are honest grey.
    WHEN population_2011 IS NULL     THEN 'Data Gap'
    ELSE 'Adequate'
  END                                                                                      AS desert_tier,
  specialty_tags_present,
  ARRAY_EXCEPT(all_buckets, COALESCE(specialty_tags_present, array()))                    AS specialty_tags_missing,
  CASE
    WHEN facility_count = 0          THEN 'no facilities matched'
    WHEN population_2011 IS NULL     THEN 'population_unknown'
    WHEN health_burden_index IS NULL THEN 'no_health_data'
    ELSE NULL
  END                                                                                     AS data_gap_reason,
  CURRENT_TIMESTAMP                                                                       AS last_computed
FROM scored;
