## Silver build (per `docs/context/silver-design.md`)

Reference tables first, foundation table last. All against warehouse `bbb24d4d4d3c9e07` via the SQL Statement Execution REST API (gRPC paths blocked by corp TLS).

| Order | File | Output | Notes |
|---|---|---|---|
| 1 | `01_pincode_district_lookup.sql` | `workspace.facilitylens_silver.pincode_district_lookup` | 19,586 pincodes; 7.55% ambiguous |
| 2 | `02_district_name_mapping.sql`   | `workspace.facilitylens_silver.district_name_mapping`   | 41 hand-curated rows; lifts NFHS join from ~80% → ~96% of pincode-matched facilities |
| 3 | `03_nfhs_district.sql`           | `workspace.facilitylens_silver.nfhs_district`           | 706 rows; only DOUBLE indicators kept (no `*`/`(n)` suppression markers) |
| 4 | `04_district_population.sql`     | `workspace.facilitylens_silver.district_population`     | 610 rows from Census 2011 CSV at `/Volumes/.../reference/` |
| 5 | `05_specialty_taxonomy.sql`      | `workspace.facilitylens_silver.specialty_taxonomy`      | 12 buckets, raw-string regex (Spark `r'...'`) |
| 6 | `06_facilities_enriched.sql`     | `workspace.facilitylens_silver.facilities_enriched`     | 9,863 rows post-junk-filter + facility_pk dedup |
| 7 | `07_census_district_mapping.sql` | `workspace.facilitylens_silver.census_district_mapping` | 40 hand-curated rows; lifts Census↔NFHS join 77.5% → 96.4% (T2 desert population) |
| 8 | `08_pincode_centroid.sql`        | `workspace.facilitylens_silver.pincode_centroid`        | 3,168 rows; CTAS over `facilities_enriched` for T3 referral lat/lon when user supplies a pincode |

### Run all (sequential; 1–5 + 7 are independent, 6 depends on 1+2, 8 depends on 6)

```bash
for f in scripts/silver/0*.sql; do
  databricks --profile hackathon api post /api/2.0/sql/statements \
    --json "$(jq -n --arg sql "$(cat $f)" \
      '{statement:$sql, warehouse_id:"bbb24d4d4d3c9e07", wait_timeout:"50s", format:"JSON_ARRAY", disposition:"INLINE"}')"
done
```

### Verification (canonical numbers from §1)

| Metric | Canonical | Actual | ✓ |
|---|---:|---:|:-:|
| Facilities (silver) | 9,970 | 9,863 | close |
| Pincode matched | 90.5% | 90.53% | ✓ |
| Pincode ambiguous | 5.1% | 5.11% | ✓ |
| Pincode unmatched | 4.4% | 4.35% | ✓ |
| NFHS-matched (after mapping) | 88–90% projected | **91.89%** | beats |
| Consistency flag | 68 | 68 | ✓ |
| Out-of-bounds lat/lon | 6 | 6 | ✓ |
| Authoritative source | 1,236 | 1,216 | close |
| Domains p50 / p90 | 5 / 15 | 5 / 15 | ✓ |

The 9,863 vs 9,970 gap comes from two filters that compound: junk-row filter (`n_fields_populated_total < 7` — lat/lon count as 2 fields, plus the description filter) and the facility_pk dedup that collapses 11 full-row duplicate groups. Easily reversed if the team prefers the wider 9,970-row cohort: drop the `lat IS NOT NULL` / `lon IS NOT NULL` from the denominator or relax the threshold to 6.
