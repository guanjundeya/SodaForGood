-- Silver §6.3 — pincode_centroid (T3 only).
--
-- Derive a per-pincode (lat, lon) centroid from the facility cloud itself.
-- Bronze india_post_pincode_directory has lat/lon columns but they're junk
-- (silver-design §4 drops them); this CTAS is self-consistent with everything
-- else we render. ~3,217 rows (one per pincode that has ≥1 in-bounds facility).
--
-- Read pattern: app loads the whole table once at boot for O(1) lookup.

CREATE OR REPLACE TABLE workspace.facilitylens_silver.pincode_centroid AS
SELECT
  address_zipOrPostcode                AS pincode,
  AVG(latitude)                        AS lat,
  AVG(longitude)                       AS lon,
  COUNT(*)                             AS n_facilities
FROM workspace.facilitylens_silver.facilities_enriched
WHERE is_in_india_bounds = TRUE
  AND address_zipOrPostcode IS NOT NULL
GROUP BY address_zipOrPostcode;
