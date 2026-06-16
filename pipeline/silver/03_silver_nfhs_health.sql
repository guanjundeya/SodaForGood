-- Silver: Cleaned NFHS-5 district health indicators
-- Source: databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.nfhs_5_district_health_indicators
-- Output: workspace.facilitylens.silver_nfhs_health
--
-- Cleaning applied:
--   1. TRIM district_name and state_ut (trailing spaces in source)
--   2. UPPER-case for consistent join keys
--   3. Keep only DOUBLE indicator columns (STRING cols have '*' and '(n)' values)
--   4. Rename verbose column names to short aliases
--   5. Compute composite health_burden_index (avg of 3 core indicators / 100)

CREATE OR REPLACE TABLE workspace.facilitylens.silver_nfhs_health AS
SELECT
  UPPER(TRIM(district_name)) AS district_name,
  UPPER(TRIM(state_ut)) AS state_ut,

  -- Survey metadata
  households_surveyed,

  -- Core health burden indicators (all DOUBLE, range 0-100)
  all_w15_49_who_are_anaemic_pct AS anaemia_pct,
  w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct AS diabetes_pct,
  w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct AS hypertension_pct,

  -- Maternal & reproductive health
  institutional_birth_5y_pct,
  fp_unmet_total_cm_w15_49_7_pct AS unmet_fp_pct,
  women_age_30_49_years_ever_undergone_a_cervical_screen_pct AS cervical_screen_pct,

  -- Composite burden index: average of 3 core indicators normalized to 0-1
  (
    COALESCE(all_w15_49_who_are_anaemic_pct, 0)
    + COALESCE(w15_plus_with_high_or_very_high_gt_140_mg_dl_blood_sugar_or_pct, 0)
    + COALESCE(w15_plus_with_high_bp_sys_gte_140_mmhg_and_or_dia_gte_90_mm_pct, 0)
  ) / 300.0 AS health_burden_index

FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.nfhs_5_district_health_indicators
WHERE all_w15_49_who_are_anaemic_pct IS NOT NULL;
