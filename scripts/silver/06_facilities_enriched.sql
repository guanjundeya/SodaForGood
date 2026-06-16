-- Silver §3 + §7 — the foundation table every track reads.
--
-- Steps (single CTAS):
--   1. clean   — clean_str() over STRINGs, TRY_CAST on numerics, parse JSON arrays
--   2. derived — facility_pk, n_sources, domains, authoritative source, specialty tags,
--                completeness counts, consistency flag, lat/lon bounds, junk_record bit
--   3. filter  — drop junk records (§3.4)
--   4. geo     — join pincode_district_lookup, derive geo_confidence + nfhs_state
--   5. nfhs    — apply district_name_mapping for the NFHS join key
--
-- Specialty patterns are inlined here (mirrors silver_specialty_taxonomy) so the
-- table stays documentation and we avoid correlated subqueries.

CREATE OR REPLACE TABLE workspace.facilitylens_silver.facilities_enriched AS
WITH cleaned AS (
  SELECT
    -- ───────── identifiers / names ─────────
    CASE WHEN unique_id IS NULL OR LOWER(TRIM(unique_id)) IN ('null','') THEN NULL ELSE TRIM(unique_id) END AS unique_id,
    CASE WHEN name      IS NULL OR LOWER(TRIM(name))      IN ('null','') THEN NULL ELSE TRIM(name)      END AS name,
    CASE WHEN facilityTypeId IS NULL OR LOWER(TRIM(facilityTypeId)) IN ('null','') THEN NULL ELSE TRIM(facilityTypeId) END AS facilityTypeId,
    CASE WHEN operatorTypeId IS NULL OR LOWER(TRIM(operatorTypeId)) IN ('null','') THEN NULL ELSE TRIM(operatorTypeId) END AS operatorTypeId,

    -- ───────── address ─────────
    CASE WHEN address_line1 IS NULL OR LOWER(TRIM(address_line1)) IN ('null','') THEN NULL ELSE TRIM(address_line1) END AS address_line1,
    CASE WHEN address_line2 IS NULL OR LOWER(TRIM(address_line2)) IN ('null','') THEN NULL ELSE TRIM(address_line2) END AS address_line2,
    CASE WHEN address_line3 IS NULL OR LOWER(TRIM(address_line3)) IN ('null','') THEN NULL ELSE TRIM(address_line3) END AS address_line3,
    CASE WHEN address_city  IS NULL OR LOWER(TRIM(address_city))  IN ('null','') THEN NULL ELSE TRIM(address_city)  END AS address_city,
    CASE WHEN address_stateOrRegion IS NULL OR LOWER(TRIM(address_stateOrRegion)) IN ('null','') THEN NULL ELSE TRIM(address_stateOrRegion) END AS address_stateOrRegion,
    CASE WHEN address_zipOrPostcode IS NULL OR LOWER(TRIM(address_zipOrPostcode)) IN ('null','') THEN NULL ELSE TRIM(address_zipOrPostcode) END AS address_zipOrPostcode,

    -- ───────── coordinates (already DOUBLE) ─────────
    latitude,
    longitude,

    -- ───────── numerics (string -> int) ─────────
    CASE
      WHEN TRY_CAST(NULLIF(NULLIF(TRIM(yearEstablished), 'null'), '') AS INT) BETWEEN 1850 AND 2026
        THEN TRY_CAST(NULLIF(NULLIF(TRIM(yearEstablished), 'null'), '') AS INT)
      ELSE NULL
    END                                                                                AS yearEstablished,
    TRY_CAST(NULLIF(NULLIF(TRIM(numberDoctors), 'null'), '') AS INT)                   AS numberDoctors,
    TRY_CAST(NULLIF(NULLIF(TRIM(capacity),      'null'), '') AS INT)                   AS capacity,
    TRY_CAST(NULLIF(NULLIF(TRIM(distinct_social_media_presence_count), 'null'), '') AS INT)  AS distinct_social_media_presence_count,
    TRY_CAST(NULLIF(NULLIF(TRIM(engagement_metrics_n_followers), 'null'), '') AS INT)        AS engagement_metrics_n_followers,

    -- ───────── recency_of_page_update -> DATE ─────────
    TRY_CAST(NULLIF(NULLIF(TRIM(recency_of_page_update), 'null'), '') AS DATE)         AS recency_of_page_update,

    -- ───────── free-text strings ─────────
    CASE WHEN description IS NULL OR LOWER(TRIM(description)) IN ('null','') THEN NULL ELSE TRIM(description) END AS description,

    -- ───────── JSON arrays (parsed, phantom-cleaned) ─────────
    FILTER(
      COALESCE(TRY_CAST(FROM_JSON(specialties, 'array<string>') AS array<string>), array()),
      x -> x IS NOT NULL AND TRIM(x) != ''
    )                                                                                  AS specialties_clean,
    FILTER(
      COALESCE(TRY_CAST(FROM_JSON(capability,  'array<string>') AS array<string>), array()),
      x -> x IS NOT NULL AND TRIM(x) != ''
    )                                                                                  AS capability_clean,
    FILTER(
      COALESCE(TRY_CAST(FROM_JSON(procedure,   'array<string>') AS array<string>), array()),
      x -> x IS NOT NULL AND TRIM(x) != ''
    )                                                                                  AS procedure_clean,
    FILTER(
      COALESCE(TRY_CAST(FROM_JSON(equipment,   'array<string>') AS array<string>), array()),
      x -> x IS NOT NULL AND TRIM(x) != ''
    )                                                                                  AS equipment_clean,
    FILTER(
      COALESCE(TRY_CAST(FROM_JSON(phone_numbers,'array<string>') AS array<string>), array()),
      x -> x IS NOT NULL AND TRIM(x) != ''
    )                                                                                  AS phone_numbers_clean,
    -- source_urls and source_types are PARALLEL arrays in bronze and the FDR pipeline
    -- doesn't always emit them at the same length (URL gaps at high indexes are common,
    -- type stays full). Filtering them independently desyncs row N's URL from row N's type
    -- and the detail-page Sources table renders the wrong type label. We zip them at
    -- the position level, drop pairs where the URL is empty, and expose the paired
    -- ARRAY<STRUCT<url, type>> for the app to render.
    FILTER(
      ARRAYS_ZIP(
        COALESCE(TRY_CAST(FROM_JSON(source_urls,  'array<string>') AS array<string>), array()),
        COALESCE(TRY_CAST(FROM_JSON(source_types, 'array<string>') AS array<string>), array())
      ),
      z -> z['0'] IS NOT NULL AND TRIM(z['0']) != ''
    )                                                                                  AS source_links_clean,
    FILTER(
      COALESCE(TRY_CAST(FROM_JSON(source_ids,   'array<string>') AS array<string>), array()),
      x -> x IS NOT NULL AND TRIM(x) != ''
    )                                                                                  AS source_ids_clean,

    -- ───────── single-string contacts ─────────
    CASE WHEN officialPhone   IS NULL OR LOWER(TRIM(officialPhone))   IN ('null','') THEN NULL ELSE TRIM(officialPhone)   END AS officialPhone,
    CASE WHEN email           IS NULL OR LOWER(TRIM(email))           IN ('null','') THEN NULL ELSE TRIM(email)           END AS email,
    CASE WHEN officialWebsite IS NULL OR LOWER(TRIM(officialWebsite)) IN ('null','') THEN NULL ELSE TRIM(officialWebsite) END AS officialWebsite,
    CASE WHEN facebookLink    IS NULL OR LOWER(TRIM(facebookLink))    IN ('null','') THEN NULL ELSE TRIM(facebookLink)    END AS facebookLink

  FROM workspace.facilitylens_bronze.facilities
),

derived AS (
  SELECT
    c.*,

    MD5(CONCAT_WS('|',
      COALESCE(unique_id, ''),
      COALESCE(name, ''),
      COALESCE(address_zipOrPostcode, '')
    ))                                                                                  AS facility_pk,

    -- Source counts
    SIZE(source_ids_clean)                                                              AS n_sources,

    -- Distinct registrable domains across source_urls (capped at 15)
    LEAST(15, SIZE(ARRAY_DISTINCT(
      FILTER(
        TRANSFORM(source_links_clean, z -> LOWER(REGEXP_EXTRACT(z['0'], '://([^/]+)', 1))),
        h -> h IS NOT NULL AND h != ''
      )
    )))                                                                                 AS n_distinct_domains,

    -- Any authoritative source URL?
    EXISTS(
      source_links_clean,
      z -> LOWER(z['0']) RLIKE r'(\.gov\.in|\.nic\.in|pmc\.ncbi\.nlm\.nih\.gov|wikipedia\.org)'
    )                                                                                   AS has_authoritative_source,

    -- Free-text blob used by specialty tagger (lowercased once)
    LOWER(CONCAT_WS(' ',
      ARRAY_JOIN(specialties_clean, ' '),
      ARRAY_JOIN(capability_clean,  ' '),
      ARRAY_JOIN(procedure_clean,   ' '),
      ARRAY_JOIN(equipment_clean,   ' ')
    ))                                                                                  AS _specialty_blob,

    -- Lat/lon validity
    (latitude  IS NOT NULL AND longitude IS NOT NULL
       AND latitude  BETWEEN 8 AND 37
       AND longitude BETWEEN 68 AND 97)                                                 AS is_in_india_bounds,

    -- Consistency: large hospital reporting 1-3 doctors
    (capacity >= 200 AND numberDoctors BETWEEN 1 AND 3)                                 AS consistency_flag

  FROM cleaned c
),

tagged AS (
  SELECT
    d.*,

    -- 12-bucket specialty tagging (mirrors silver_specialty_taxonomy)
    ARRAY_DISTINCT(FILTER(ARRAY(
      CASE WHEN _specialty_blob RLIKE r'cardio|cardiac|heart|cath\b|angio|coronary'           THEN 'cardiac'             END,
      CASE WHEN _specialty_blob RLIKE r'oncolog|cancer|chemo|radiothera|tumou?r'              THEN 'oncology'            END,
      CASE WHEN _specialty_blob RLIKE r'matern|obstet|gynec|gynaec|labour|delivery|midwif'    THEN 'maternal'            END,
      CASE WHEN _specialty_blob RLIKE r'orthop|joint replacement|spine|fracture|arthroscop'   THEN 'orthopedic'          END,
      CASE WHEN _specialty_blob RLIKE r'dental|dentist|endodont|orthodont|periodont'          THEN 'dental'              END,
      CASE WHEN _specialty_blob RLIKE r'ophthalm|eye|cataract|retina|lasik'                   THEN 'ophthalmology'       END,
      CASE WHEN _specialty_blob RLIKE r'general surger|laparoscop|hernia|appendect|cholecyst' THEN 'general_surgery'     END,
      CASE WHEN _specialty_blob RLIKE r'emergenc|trauma|24/?7|critical care|icu\b'            THEN 'emergency'           END,
      CASE WHEN _specialty_blob RLIKE r'mri\b|ct scan|x.?ray|ultrasound|sonograph|radiolog'   THEN 'diagnostic_imaging'  END,
      CASE WHEN _specialty_blob RLIKE r'dialys|nephrolog|kidney'                              THEN 'dialysis'            END,
      CASE WHEN _specialty_blob RLIKE r'neurolog|neurosurg|stroke|epilep'                     THEN 'neurology'           END,
      CASE WHEN _specialty_blob RLIKE r'p[ae]diatric|neonat|child health|nicu'                THEN 'pediatric'           END
    ), b -> b IS NOT NULL))                                                             AS specialty_tags,

    -- Field-population counts. Two distinct denominators (see §3.3 — never use a bare name).
    -- _key (denom 5): for trust scoring's completeness component
    (CASE WHEN name              IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN SIZE(capability_clean) > 0   THEN 1 ELSE 0 END
   + CASE WHEN SIZE(procedure_clean)  > 0   THEN 1 ELSE 0 END
   + CASE WHEN SIZE(equipment_clean)  > 0   THEN 1 ELSE 0 END
   + CASE WHEN description       IS NOT NULL THEN 1 ELSE 0 END
    )                                                                                   AS n_fields_populated_key,

    -- _total (denom 12): for junk filtering
    (CASE WHEN name              IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN SIZE(capability_clean) > 0   THEN 1 ELSE 0 END
   + CASE WHEN SIZE(procedure_clean)  > 0   THEN 1 ELSE 0 END
   + CASE WHEN SIZE(equipment_clean)  > 0   THEN 1 ELSE 0 END
   + CASE WHEN description       IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN SIZE(phone_numbers_clean) > 0 OR officialPhone IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN email             IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN officialWebsite   IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN latitude          IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN longitude         IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN yearEstablished   IS NOT NULL THEN 1 ELSE 0 END
   + CASE WHEN capacity          IS NOT NULL THEN 1 ELSE 0 END
    )                                                                                   AS n_fields_populated_total

  FROM derived d
),

facilities_clean AS (
  -- §3.4 junk filter — drop ~118 scraping artifacts
  SELECT * EXCEPT (_specialty_blob)
  FROM tagged
  WHERE NOT (n_fields_populated_total < 7 OR name IS NULL OR name LIKE '[%')
),

geo AS (
  SELECT
    fc.*,
    p.district                                                                          AS pincode_district,
    p.pincode_state                                                                     AS pincode_state,
    p.n_districts_for_pincode                                                           AS geo_ambiguity,
    -- §5.2 state normalization to NFHS form
    CASE UPPER(TRIM(p.pincode_state))
      WHEN 'MAHARASHTRA'                                  THEN 'MAHARASTRA'
      WHEN 'DELHI'                                        THEN 'NCT OF DELHI'
      WHEN 'JAMMU AND KASHMIR'                            THEN 'JAMMU & KASHMIR'
      WHEN 'ANDAMAN AND NICOBAR ISLANDS'                  THEN 'ANDAMAN & NICOBAR ISLANDS'
      WHEN 'THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU' THEN 'DADRA AND NAGAR HAVELI & DAMAN AND DIU'
      ELSE UPPER(TRIM(p.pincode_state))
    END                                                                                 AS nfhs_state,
    CASE
      WHEN p.pincode IS NULL              THEN 'unmatched'
      WHEN p.n_districts_for_pincode > 1  THEN 'ambiguous'
      ELSE 'matched'
    END                                                                                 AS geo_confidence
  FROM facilities_clean fc
  LEFT JOIN workspace.facilitylens_silver.pincode_district_lookup p
    ON fc.address_zipOrPostcode = p.pincode
),

final AS (
  SELECT
    geo.*,
    COALESCE(m.nfhs_district, geo.pincode_district)                                     AS nfhs_district
  FROM geo
  LEFT JOIN workspace.facilitylens_silver.district_name_mapping m
    ON UPPER(TRIM(geo.pincode_district)) = m.pincode_dir_district
)
-- Bronze has 11 facility_pk groups that are full-row duplicates (same unique_id,
-- name, address). Collapse to one row each so facility_pk is a real PK — required
-- by Vector Search and by the app's SQL Warehouse reads.
SELECT * EXCEPT (_rn)
FROM (
  SELECT final.*,
    ROW_NUMBER() OVER (PARTITION BY facility_pk ORDER BY unique_id) AS _rn
  FROM final
) WHERE _rn = 1;
