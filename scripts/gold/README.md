## Gold build (per `docs/context/gold-design.md`)

Build order matters: T2 reads T1 (`trust_scores.overall_score >= 40` filter), and T3 enriches with the trust band. T4 is independent.

| Order | File | Output | Depends on |
|---|---|---|---|
| 1 | `01_trust_scores.sql`            | `workspace.facilitylens_gold.trust_scores`           | silver |
| 2 | `02_district_desert_scores.sql`  | `workspace.facilitylens_gold.district_desert_scores` | silver + T1 |
| 3 | `03_data_quality_report.sql`     | `workspace.facilitylens_gold.data_quality_report`    | bronze + silver (no T1/T2 dep) |
| 4 | `04_facility_index_source.sql`   | `workspace.facilitylens_gold.facility_index_source`  | silver + T1 (CDF enabled for VS delta_sync) |

### Verification

| Table | Rows | Notes |
|---|---:|---|
| `trust_scores` | 9,863 | 24% Green / 57% Amber / 19% Red. Median 58. |
| `district_desert_scores` | 764 | 2 Confirmed / 59 Likely / 332 Data Gap / 371 Adequate. P75 burden = 0.366. |
| `data_quality_report` | 9 | Matches §4.2 numbers (capacity 75%, doctors 64% + 68 flag, geo 4.4% unmatched, junk 214). |
| `facility_index_source` | 9,863 | CDF enabled, embedding_text avg 2.7K chars. Ready for VS delta_sync. |

### Run all (sequential)

```bash
for f in scripts/gold/01_trust_scores.sql \
         scripts/gold/02_district_desert_scores.sql \
         scripts/gold/03_data_quality_report.sql \
         scripts/gold/04_facility_index_source.sql; do
  databricks --profile hackathon api post /api/2.0/sql/statements \
    --json "$(jq -n --arg sql "$(cat $f)" \
      '{statement:$sql, warehouse_id:"bbb24d4d4d3c9e07", wait_timeout:"50s", format:"JSON_ARRAY", disposition:"INLINE"}')"
done
```

### Notes

- **`facility_pk` uniqueness.** Bronze has 11 facility_pk groups that are full-row duplicates (same unique_id+name+zip). Silver collapses these in `06_facilities_enriched.sql` so VS gets a real PK. Without that, the join in `facility_index_source` cross-multiplied to 9,896 rows.
- **Census↔NFHS coverage.** `silver/07_census_district_mapping.sql` lifts join from 77.5% → 96.4%. The 22-row residue is structurally non-mappable (Delhi sub-zones that NFHS aggregates).
- **Trust band calibration.** Cutpoints 70/40 left distribution at 24/57/19 vs target 30/50/20. Per gold-design §2.3 these are sketches with ±5 latitude — left at 70/40. Lower to 65 if demo wants more Greens.
- **P75 burden threshold.** `desert_tier` uses national P75 (0.366). Per gold-design §3.4 we can switch to per-state if the national threshold skews to one geography — current top-15 is Bihar/Jharkhand/Assam/UP, which is the right answer for the Foundation.
