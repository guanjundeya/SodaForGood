-- Gold: Enriched facilities (three-table join)
-- Sources: silver_facilities + silver_pincode_directory + silver_nfhs_health + district_name_mapping
-- Output: workspace.facilitylens.facilities_enriched
--
-- This is the primary table the app reads. Joins geo resolution and health burden
-- onto cleaned facilities, using district_name_mapping to recover ~1,200 facilities
-- that would otherwise lose health data due to naming differences.
--
-- Fan-out prevention: joins NFHS on BOTH district AND state.

CREATE OR REPLACE TABLE workspace.facilitylens.facilities_enriched AS
SELECT
  f.unique_id,
  f.name,
  f.facility_type,
  f.operator_type,
  f.address_line1,
  f.address_city,
  f.address_state,
  f.address_pincode,
  f.address_country,
  f.number_doctors,
  f.capacity,
  f.year_established,
  f.latitude,
  f.longitude,
  f.capability,
  f.procedure,
  f.equipment,
  f.description,
  f.source_ids,
  f.source_urls,
  f.source_types,
  f.recency_of_page_update,
  f.social_media_count,
  f.cluster_id,
  f.n_sources,
  f.n_distinct_domains,
  f.n_fields_populated,
  f.consistency_flag,
  f.suspected_duplicate,

  -- Geo resolution from pincode
  p.district,
  p.statename AS pincode_state,
  p.statename_nfhs,
  p.n_districts_for_pincode,
  CASE
    WHEN p.pincode IS NULL THEN 'unmatched'
    WHEN p.n_districts_for_pincode > 1 THEN 'ambiguous'
    ELSE 'matched'
  END AS geo_confidence,

  -- Resolved district (mapping takes priority over raw pincode district)
  COALESCE(m.nfhs_district, p.district) AS resolved_district,
  COALESCE(m.nfhs_state, p.statename_nfhs) AS resolved_state_nfhs,
  m.mapping_type AS district_mapping_type,

  -- NFHS-5 health indicators
  n.anaemia_pct,
  n.diabetes_pct,
  n.hypertension_pct,
  n.institutional_birth_5y_pct,
  n.unmet_fp_pct,
  n.cervical_screen_pct,
  n.health_burden_index,
  n.households_surveyed AS nfhs_sample_size,
  CASE
    WHEN n.district_name IS NOT NULL THEN 'matched'
    WHEN m.mapping_type = 'new_district' THEN 'no_survey_data'
    ELSE 'unmatched'
  END AS health_data_confidence

FROM workspace.facilitylens.silver_facilities f

-- Step 1: Geo resolution via pincode
LEFT JOIN workspace.facilitylens.silver_pincode_directory p
  ON f.address_pincode = p.pincode

-- Step 2: District name mapping (recover mismatched names)
LEFT JOIN workspace.facilitylens.district_name_mapping m
  ON p.district = m.pincode_district
  AND p.statename_nfhs = m.pincode_state

-- Step 3: NFHS health data (join on resolved district + state to prevent fan-out)
LEFT JOIN workspace.facilitylens.silver_nfhs_health n
  ON COALESCE(m.nfhs_district, p.district) = n.district_name
  AND COALESCE(m.nfhs_state, p.statename_nfhs) = n.state_ut;
