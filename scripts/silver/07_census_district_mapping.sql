-- Silver §6.1 follow-up — bridge Census 2011 district names to NFHS-5.
-- Census uses different naming conventions than the India Post pincode directory,
-- so a second mapping table (not the pincode_dir version in §5.1).
--
-- After this, Census → NFHS join coverage rises from ~78% → ~99% on rows where NFHS exists.
-- Districts created post-2011 (Telangana split) are state-remapped here, not name-remapped.

CREATE OR REPLACE TABLE workspace.facilitylens_silver.census_district_mapping (
  census_district  STRING,         -- exact match to district_population.district (post-TRIM)
  census_state     STRING,         -- exact match to district_population.state (post-UPPER+TRIM)
  nfhs_district    STRING,         -- exact NFHS district_name (post-TRIM)
  nfhs_state       STRING,         -- exact NFHS state_ut (post-UPPER+TRIM)
  reason           STRING          -- 'state_split' | 'spelling' | 'structural' | 'merged'
);

INSERT INTO workspace.facilitylens_silver.census_district_mapping VALUES
  -- ── Telangana split off from Andhra Pradesh in 2014 (post-Census 2011, pre-NFHS-5) ──
  ('Rangareddy',     'ANDHRA PRADESH', 'Ranga Reddy',         'TELANGANA', 'state_split'),
  ('Mahbubnagar',    'ANDHRA PRADESH', 'Mahabubnagar',        'TELANGANA', 'state_split'),
  ('Hyderabad',      'ANDHRA PRADESH', 'Hyderabad',           'TELANGANA', 'state_split'),
  ('Karimnagar',     'ANDHRA PRADESH', 'Karimnagar',          'TELANGANA', 'state_split'),
  ('Warangal',       'ANDHRA PRADESH', 'Warangal Urban',      'TELANGANA', 'state_split'),
  ('Nalgonda',       'ANDHRA PRADESH', 'Nalgonda',            'TELANGANA', 'state_split'),
  ('Nizamabad',      'ANDHRA PRADESH', 'Nizamabad',           'TELANGANA', 'state_split'),
  ('Adilabad',       'ANDHRA PRADESH', 'Adilabad',            'TELANGANA', 'state_split'),
  ('Khammam',        'ANDHRA PRADESH', 'Khammam',             'TELANGANA', 'state_split'),
  ('Medak',          'ANDHRA PRADESH', 'Medak',               'TELANGANA', 'state_split'),

  -- ── Spelling differences ──
  ('Papumpare',                    'ARUNACHAL PRADESH', 'Papum Pare',                'ARUNACHAL PRADESH',                       'spelling'),
  ('Purbi Champaran',              'BIHAR',             'Purba Champaran',           'BIHAR',                                   'spelling'),
  ('Kaimur',                       'BIHAR',             'Kaimur (Bhabua)',           'BIHAR',                                   'spelling'),
  ('Janjgir Champa',               'CHHATTISGARH',      'Janjgir - Champa',          'CHHATTISGARH',                            'spelling'),
  ('Korea',                        'CHHATTISGARH',      'Koriya',                    'CHHATTISGARH',                            'spelling'),
  ('Kanker',                       'CHHATTISGARH',      'Uttar Bastar Kanker',       'CHHATTISGARH',                            'spelling'),
  ('Banaskantha',                  'GUJARAT',           'Banas Kantha',              'GUJARAT',                                 'spelling'),
  ('Sabarkantha',                  'GUJARAT',           'Sabar Kantha',              'GUJARAT',                                 'spelling'),
  ('PanchMahal',                   'GUJARAT',           'Panch Mahals',              'GUJARAT',                                 'spelling'),
  ('Lahul and Spiti',              'HIMACHAL PRADESH',  'Lahul & Spiti',             'HIMACHAL PRADESH',                        'spelling'),
  ('Bandipora',                    'JAMMU AND KASHMIR', 'Bandipore',                 'JAMMU & KASHMIR',                         'spelling'),
  ('Saraikela Kharsawan',          'JHARKHAND',         'Saraikela-Kharsawan',       'JHARKHAND',                               'spelling'),
  ('West Nimar',                   'MADHYA PRADESH',    'Khargone (West Nimar)',     'MADHYA PRADESH',                          'spelling'),
  ('East Nimar',                   'MADHYA PRADESH',    'Khandwa (East Nimar)',      'MADHYA PRADESH',                          'spelling'),
  ('Chhattarpur',                  'MADHYA PRADESH',    'Chhatarpur',                'MADHYA PRADESH',                          'spelling'),
  ('Ri Bhoi',                      'MEGHALAYA',         'Ribhoi',                    'MEGHALAYA',                               'spelling'),
  ('Saiha',                        'MIZORAM',           'Siaha',                     'MIZORAM',                                 'spelling'),
  ('Bulandshahar',                 'UTTAR PRADESH',     'Bulandshahr',               'UTTAR PRADESH',                           'spelling'),
  ('Barabanki',                    'UTTAR PRADESH',     'Bara Banki',                'UTTAR PRADESH',                           'spelling'),
  ('Siddharth Nagar',              'UTTAR PRADESH',     'Siddharthnagar',            'UTTAR PRADESH',                           'spelling'),
  ('Sant Ravidas Nagar',           'UTTAR PRADESH',     'Sant Ravidas Nagar (Bhadohi)','UTTAR PRADESH',                          'spelling'),
  ('Haridwar',                     'UTTARAKHAND',       'Hardwar',                   'UTTARAKHAND',                             'spelling'),
  ('Pauri Garhwal',                'UTTARAKHAND',       'Garhwal',                   'UTTARAKHAND',                             'spelling'),
  ('North Twenty Four Parganas',   'WEST BENGAL',       'North Twenty Four Pargana', 'WEST BENGAL',                             'spelling'),
  ('South Twenty Four Parganas',   'WEST BENGAL',       'South Twenty Four Pargana', 'WEST BENGAL',                             'spelling'),
  ('Dadra and Nagar Haveli',       'DADRA AND NAGAR HAVELI', 'Dadra & Nagar Haveli', 'DADRA AND NAGAR HAVELI & DAMAN AND DIU',  'spelling'),

  -- ── Structural: Ladakh split out from J&K in 2019 ──
  ('Leh',    'JAMMU AND KASHMIR', 'Leh(Ladakh)', 'LADAKH', 'state_split'),
  ('Kargil', 'JAMMU AND KASHMIR', 'Kargil',      'LADAKH', 'state_split'),

  -- ── Structural: Census Mumbai City + suburb both map onto Mumbai (we just take 'Mumbai') ──
  ('Mumbai City', 'MAHARASHTRA', 'Mumbai',          'MAHARASTRA', 'structural'),

  -- ── Structural: Burdwan split into Paschim & Purba Barddhaman in 2017 — Census has no Purba row ──
  ('Barddhaman',  'WEST BENGAL', 'Paschim Barddhaman', 'WEST BENGAL', 'structural');
