-- Silver §6.1 — Census 2011 district population (T2 only)
-- Source: /Volumes/workspace/facilitylens_bronze/reference/census2011.csv (already uploaded)
-- 609/640 districts (~95%). Used for hospitals_per_100k denominator and rank comparisons,
-- not absolute claims (last national census; 2021 cycle delayed).

CREATE OR REPLACE TABLE workspace.facilitylens_silver.district_population AS
SELECT
  TRIM(State)                                                      AS state,
  TRIM(District)                                                   AS district,
  CAST(REPLACE(Population, ',', '') AS BIGINT)                     AS population_2011,
  TRY_CAST(REGEXP_EXTRACT(Growth, '(-?[0-9.]+)', 1) AS DOUBLE)     AS growth_2001_2011_pct,
  TRY_CAST(`Sex-Ratio` AS INT)                                     AS sex_ratio,
  TRY_CAST(Literacy AS DOUBLE)                                     AS literacy_pct
FROM read_files('/Volumes/workspace/facilitylens_bronze/reference/census2011.csv',
                format => 'csv', header => true);
