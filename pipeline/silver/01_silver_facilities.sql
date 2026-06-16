-- Silver: Cleaned facilities
-- Source: databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities
-- Output: workspace.facilitylens.silver_facilities
--
-- Cleaning applied:
--   1. Remove junk rows (name is null/JSON/empty)
--   2. Convert string "null" → SQL NULL for key columns
--   3. Cast numeric columns to proper types
--   4. Flag suspected duplicates (same name+city+state)
--   5. Flag consistency issues (large hospital with 1 doctor)
--   6. Compute n_fields_populated (5 key fields)
--   7. Clamp lat/lon outliers to NULL

CREATE OR REPLACE TABLE workspace.facilitylens.silver_facilities AS
WITH cleaned AS (
  SELECT
    unique_id,
    TRIM(name) AS name,
    NULLIF(NULLIF(TRIM(facilityTypeId), 'null'), '') AS facility_type,
    NULLIF(NULLIF(TRIM(operatorTypeId), 'null'), '') AS operator_type,

    -- Address fields: normalize string nulls
    NULLIF(NULLIF(TRIM(address_line1), 'null'), '')            AS address_line1,
    NULLIF(NULLIF(TRIM(address_city), 'null'), '')             AS address_city,
    NULLIF(NULLIF(TRIM(address_stateOrRegion), 'null'), '')    AS address_state,
    NULLIF(NULLIF(TRIM(address_zipOrPostcode), 'null'), '')    AS address_pincode,
    NULLIF(NULLIF(TRIM(address_country), 'null'), '')  AS address_country,

    -- Numeric fields: cast from string
    TRY_CAST(NULLIF(NULLIF(TRIM(numberDoctors), 'null'), '') AS INT)    AS number_doctors,
    TRY_CAST(NULLIF(NULLIF(TRIM(capacity), 'null'), '') AS INT)         AS capacity,
    TRY_CAST(NULLIF(NULLIF(TRIM(yearEstablished), 'null'), '') AS INT)  AS year_established,

    -- Coordinates: NULL if outside India bounds
    CASE
      WHEN latitude IS NOT NULL AND latitude BETWEEN 6.5 AND 37.5 THEN latitude
      ELSE NULL
    END AS latitude,
    CASE
      WHEN longitude IS NOT NULL AND longitude BETWEEN 68.0 AND 97.5 THEN longitude
      ELSE NULL
    END AS longitude,

    -- Text fields: normalize but keep as-is (JSON array strings)
    CASE
      WHEN capability IN ('null', '[]', '[""]', '') OR capability IS NULL THEN NULL
      ELSE capability
    END AS capability,
    CASE
      WHEN procedure IN ('null', '[]', '[""]', '') OR procedure IS NULL THEN NULL
      ELSE procedure
    END AS procedure,
    CASE
      WHEN equipment IN ('null', '[]', '[""]', '') OR equipment IS NULL THEN NULL
      ELSE equipment
    END AS equipment,
    CASE
      WHEN description IN ('null', '') OR description IS NULL THEN NULL
      WHEN LENGTH(TRIM(description)) <= 10 THEN NULL
      ELSE TRIM(description)
    END AS description,

    -- Source provenance
    NULLIF(NULLIF(TRIM(source_ids), 'null'), '') AS source_ids,
    NULLIF(NULLIF(TRIM(source_urls), 'null'), '') AS source_urls,
    NULLIF(NULLIF(TRIM(source_types), 'null'), '') AS source_types,

    -- Digital activity
    NULLIF(NULLIF(TRIM(recency_of_page_update), 'null'), '') AS recency_of_page_update,
    TRY_CAST(NULLIF(NULLIF(TRIM(distinct_social_media_presence_count), 'null'), '') AS INT) AS social_media_count,

    -- Cluster (weak signal but needed for trust formula)
    NULLIF(NULLIF(TRIM(cluster_id), 'null'), '') AS cluster_id

  FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities
  WHERE name IS NOT NULL
    AND TRIM(name) != ''
    AND name != 'null'
    AND name NOT LIKE '[%'
),

with_derived AS (
  SELECT
    c.*,

    -- Source count
    CASE
      WHEN c.source_ids IS NOT NULL THEN SIZE(SPLIT(c.source_ids, ','))
      ELSE 0
    END AS n_sources,

    -- Domain diversity
    SIZE(ARRAY_DISTINCT(
      FILTER(
        TRANSFORM(
          FILTER(
            SPLIT(REGEXP_REPLACE(COALESCE(c.source_urls, ''), '[\\[\\]"]', ''), ','),
            x -> x != ''
          ),
          u -> REGEXP_EXTRACT(u, '://([^/]+)', 1)
        ),
        h -> h IS NOT NULL AND h != ''
      )
    )) AS n_distinct_domains,

    -- Completeness: 5 key fields
    (CASE WHEN c.number_doctors IS NOT NULL AND c.number_doctors > 0 THEN 1 ELSE 0 END
   + CASE WHEN c.capacity IS NOT NULL AND c.capacity > 0 THEN 1 ELSE 0 END
   + CASE WHEN c.year_established IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN c.latitude IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN c.address_pincode IS NOT NULL THEN 1 ELSE 0 END
    ) AS n_fields_populated,

    -- Consistency flag: large hospital with suspiciously few doctors
    CASE
      WHEN c.capacity > 200 AND c.number_doctors IS NOT NULL AND c.number_doctors BETWEEN 1 AND 3
      THEN TRUE ELSE FALSE
    END AS consistency_flag,

    -- Duplicate detection
    ROW_NUMBER() OVER (
      PARTITION BY LOWER(TRIM(c.name)), LOWER(c.address_city), LOWER(c.address_state)
      ORDER BY
        CASE WHEN c.source_ids IS NOT NULL THEN SIZE(SPLIT(c.source_ids, ',')) ELSE 0 END DESC,
        c.unique_id
    ) AS dup_rank

  FROM cleaned c
)

SELECT
  *,
  CASE WHEN dup_rank > 1 THEN TRUE ELSE FALSE END AS suspected_duplicate
FROM with_derived;
