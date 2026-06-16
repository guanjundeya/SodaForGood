-- Silver §6 — slim NFHS-5 from 109 cols → 12 we actually score against.
-- Source has DOUBLE indicators (clean) and STRING indicators (`*`/`(n)` suppression markers).
-- We keep only DOUBLE — drops the "did anyone remember to filter?" footgun.
-- TRIM() is mandatory: NFHS district_name + state_ut have trailing spaces.

CREATE OR REPLACE TABLE workspace.facilitylens_silver.nfhs_district AS
SELECT
  TRIM(district_name)                                                   AS district_name,
  TRIM(state_ut)                                                        AS state_ut,
  households_surveyed                                                   AS sample_size,
  -- Health burden (T2 burden index)
  all_w15_49_who_are_anaemic_pct                                        AS anaemia_pct,
  w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct       AS diabetes_pct,
  w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct       AS hypertension_pct,
  -- Maternal (inverse: low = need)
  institutional_birth_5y_pct                                            AS institutional_birth_pct,
  fp_unmet_total_cm_w15_49_7_pct                                        AS fp_unmet_pct,
  -- Cancer screening gap (inverse: low = gap)
  women_age_30_49_years_ever_undergone_a_cervical_screen_pct            AS cervical_screen_pct,
  -- Context
  hh_member_covered_health_insurance_pct                                AS health_insurance_pct,
  women_age_15_49_who_are_literate_pct                                  AS women_literacy_pct
FROM workspace.facilitylens_bronze.nfhs_5_district_health_indicators;
