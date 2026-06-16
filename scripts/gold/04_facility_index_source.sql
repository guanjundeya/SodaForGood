-- Gold §5 — T3 facility_index_source. Projection of facilities_enriched
-- shaped for Vector Search ingestion. Vector Search delta-syncs this table.
-- TBLPROPERTIES delta.enableChangeDataFeed = true is REQUIRED for delta_sync.

CREATE OR REPLACE TABLE workspace.facilitylens_gold.facility_index_source
TBLPROPERTIES (delta.enableChangeDataFeed = true)
AS
SELECT
  fe.facility_pk,
  fe.unique_id,
  fe.name,
  fe.facilityTypeId,
  fe.operatorTypeId,
  fe.address_city,
  fe.address_stateOrRegion,
  fe.nfhs_district,
  fe.nfhs_state,
  fe.geo_confidence,
  fe.specialty_tags,
  CONCAT_WS(' ',
    fe.description,
    ARRAY_JOIN(fe.capability_clean,  ', '),
    ARRAY_JOIN(fe.procedure_clean,   ', '),
    ARRAY_JOIN(fe.equipment_clean,   ', '),
    ARRAY_JOIN(fe.specialties_clean, ', ')
  )                                                                    AS embedding_text,
  ts.overall_score,
  ts.band,
  fe.n_sources,
  fe.n_distinct_domains,
  fe.has_authoritative_source,
  fe.consistency_flag,
  CURRENT_TIMESTAMP                                                    AS last_computed
FROM workspace.facilitylens_silver.facilities_enriched fe
LEFT JOIN workspace.facilitylens_gold.trust_scores ts
  ON fe.facility_pk = ts.facility_pk;
