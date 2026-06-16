-- Silver §6.2 — fixed 12-bucket taxonomy + regex per bucket (T2 + T3 input)
-- Tagging is computed once in facilities_enriched against the union of
-- specialties_clean ∪ capability_clean ∪ procedure_clean ∪ equipment_clean.
--
-- Patterns use Spark SQL raw-string literals (r'...') so '\b' stays a word boundary;
-- a normal string would consume one '\' and break RLIKE.

CREATE OR REPLACE TABLE workspace.facilitylens_silver.specialty_taxonomy (
  bucket          STRING,
  regex_pattern   STRING,
  notes           STRING
);

INSERT INTO workspace.facilitylens_silver.specialty_taxonomy VALUES
  ('cardiac',            r'cardio|cardiac|heart|cath\b|angio|coronary',                  NULL),
  ('oncology',           r'oncolog|cancer|chemo|radiothera|tumou?r',                     NULL),
  ('maternal',           r'matern|obstet|gynec|gynaec|labour|delivery|midwif',           NULL),
  ('orthopedic',         r'orthop|joint replacement|spine|fracture|arthroscop',          NULL),
  ('dental',             r'dental|dentist|endodont|orthodont|periodont',                 NULL),
  ('ophthalmology',      r'ophthalm|eye|cataract|retina|lasik',                          NULL),
  ('general_surgery',    r'general surger|laparoscop|hernia|appendect|cholecyst',        NULL),
  ('emergency',          r'emergenc|trauma|24/?7|critical care|icu\b',                   NULL),
  ('diagnostic_imaging', r'mri\b|ct scan|x.?ray|ultrasound|sonograph|radiolog',          NULL),
  ('dialysis',           r'dialys|nephrolog|kidney',                                     NULL),
  ('neurology',          r'neurolog|neurosurg|stroke|epilep',                            NULL),
  ('pediatric',          r'p[ae]diatric|neonat|child health|nicu',                       NULL);
