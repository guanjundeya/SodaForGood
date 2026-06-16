# Pipeline — Medallion Architecture

```
BRONZE (read-only)                    SILVER (cleaned)                           GOLD (joined/aggregated)
──────────────────                    ───────────────                            ─────────────────────────
facilities                     →      silver_facilities                     →    facilities_enriched
india_post_pincode_directory   →      silver_pincode_directory              →    trust_scores
nfhs_5_district_health_indicators →   silver_nfhs_health                   →    district_desert_scores
                                      district_name_mapping (reference)     →    data_quality_report
```

## Silver Layer

Cleans each source table independently. No cross-table joins.

| Order | File | Output | What it cleans |
|---|---|---|---|
| 1 | `silver/01_silver_facilities.sql` | `workspace.facilitylens.silver_facilities` | String nulls → SQL NULL, cast numerics, flag dupes/consistency, filter junk |
| 2 | `silver/02_silver_pincode_directory.sql` | `workspace.facilitylens.silver_pincode_directory` | Dedup to 1 row/pincode, state name normalization for NFHS join |
| 3 | `silver/03_silver_nfhs_health.sql` | `workspace.facilitylens.silver_nfhs_health` | TRIM/UPPER names, keep only DOUBLE cols, compute health_burden_index |
| 4 | `silver/04_district_name_mapping.sql` | `workspace.facilitylens.district_name_mapping` | ~50-row lookup: Bengaluru→Bangalore, Gurugram→Gurgaon, etc. |

Silver tables have no dependencies on each other — run in any order (or parallel).

## Gold Layer

Joins silver tables and computes business metrics.

| Order | File | Output | Depends on |
|---|---|---|---|
| 1 | `gold/01_facilities_enriched.sql` | `workspace.facilitylens.facilities_enriched` | All 4 silver tables |
| 2 | `gold/02_trust_scores.sql` | `workspace.facilitylens.trust_scores` | silver_facilities (raw source for ai_classify) |
| 3 | `gold/03_district_desert_scores.sql` | `workspace.facilitylens.district_desert_scores` | facilities_enriched + trust_scores + silver_nfhs_health |
| 4 | `gold/04_data_quality_report.sql` | `workspace.facilitylens.data_quality_report` | Bronze facilities (raw) |
| – | `gold/05_user_reviews.sql` | DDL reference (runs in Lakebase Postgres) | None |

Run order: `01` → `02` → `03`. `04` is independent.

## Execution

### Run individual file

```bash
databricks --profile hackathon sql query --warehouse-id bbb24d4d4d3c9e07 -f pipeline/silver/01_silver_facilities.sql
```

### Full pipeline (sequential)

```bash
# Silver (can run in parallel)
for f in pipeline/silver/0*.sql; do
  databricks --profile hackathon sql query --warehouse-id bbb24d4d4d3c9e07 -f "$f"
done

# Gold (sequential: 01 → 02 → 03, then 04)
for f in pipeline/gold/01_facilities_enriched.sql pipeline/gold/02_trust_scores.sql pipeline/gold/03_district_desert_scores.sql pipeline/gold/04_data_quality_report.sql; do
  databricks --profile hackathon sql query --warehouse-id bbb24d4d4d3c9e07 -f "$f"
done
```

### Or run via DAB job

```bash
databricks bundle run facilitylens_pipeline --profile hackathon
```
