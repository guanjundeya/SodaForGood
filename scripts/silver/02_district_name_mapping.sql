-- Silver §5.1 — pincode-dir district name -> NFHS-5 district_name
-- Hand-curated. Three reasons: 'renamed' (post-survey), 'spelling', 'structural'.
-- Districts created post-2021 (NTR, Kamrup Metro, Chengalpattu, S.A.S Nagar,
-- Hanumakonda, Tirupati, Bapatla, Eluru, Anakapalli, etc.) have no NFHS row
-- and are deliberately omitted — they surface as data gaps with 'pincode_district' fallback.
--
-- Rebuild lifts NFHS join from ~80% to ~96% of pincode-matched facilities.

CREATE OR REPLACE TABLE workspace.facilitylens_silver.district_name_mapping (
  pincode_dir_district  STRING,
  nfhs_district         STRING,
  reason                STRING
);

INSERT INTO workspace.facilitylens_silver.district_name_mapping VALUES
  -- Renamed (post-NFHS-5 survey)
  ('BENGALURU URBAN',    'Bangalore',                  'renamed'),
  ('BENGALURU RURAL',    'Bangalore Rural',            'renamed'),
  ('GURUGRAM',           'Gurgaon',                    'renamed'),
  ('PRAYAGRAJ',          'Allahabad',                  'renamed'),
  ('BELAGAVI',           'Belgaum',                    'renamed'),
  ('MYSURU',             'Mysore',                     'renamed'),
  ('SHIVAMOGGA',         'Shimoga',                    'renamed'),
  ('TUMAKURU',           'Tumkur',                     'renamed'),
  ('KALABURAGI',         'Gulbarga',                   'renamed'),
  ('BALLARI',            'Bellary',                    'renamed'),
  ('SRI MUKTSAR SAHIB',  'Muktsar',                    'renamed'),
  ('TUTICORIN',          'Thoothukkudi',               'renamed'),
  ('AYODHYA',            'Faizabad',                   'renamed'),
  ('SPSR NELLORE',       'Sri Potti Sriramulu Nello',  'renamed'),
  -- Spelling / format
  ('MEDCHAL MALKAJGIRI', 'Medchal-Malkajgiri',         'spelling'),
  ('VISAKHAPATANAM',     'Visakhapatnam',              'spelling'),
  ('DARJEELING',         'Darjiling',                  'spelling'),
  ('HOWRAH',             'Haora',                      'spelling'),
  ('PASCHIM BARDHAMAN',  'Paschim Barddhaman',         'spelling'),
  ('RAIGAD',             'Raigarh',                    'spelling'),
  ('AHMEDNAGAR',         'Ahmadnagar',                 'spelling'),
  ('BEED',               'Bid',                        'spelling'),
  ('BULDHANA',           'Buldana',                    'spelling'),
  ('DAVANGERE',          'Davanagere',                 'spelling'),
  ('HOOGHLY',            'Hugli',                      'spelling'),
  ('COOCHBEHAR',         'Koch Bihar',                 'spelling'),
  ('HARIDWAR',           'Hardwar',                    'spelling'),
  ('UDAM SINGH NAGAR',   'Udham Singh Nagar',          'spelling'),
  ('JHUNJHUNU',          'Jhunjhunun',                 'spelling'),
  ('VILLUPURAM',         'Viluppuram',                 'spelling'),
  ('PURBI CHAMPARAN',    'Purba Champaran',            'spelling'),
  ('EAST SINGHBUM',      'Purbi Singhbhum',            'spelling'),
  ('KUSHI NAGAR',        'Kushinagar',                 'spelling'),
  ('PONDICHERRY',        'Puducherry',                 'spelling'),
  ('ARVALLI',            'Aravali',                    'spelling'),
  -- Structural (split / merged districts; map to legacy parent)
  ('24 PARAGANAS NORTH', 'North Twenty Four Pargana',  'structural'),
  ('24 PARAGANAS SOUTH', 'South Twenty Four Pargana',  'structural'),
  ('PURBA BARDHAMAN',    'Paschim Barddhaman',         'structural'),
  ('MEDINIPUR WEST',     'Paschim Medinipur',          'structural'),
  ('MEDINIPUR EAST',     'Purba Medinipur',            'structural'),
  ('TENKASI',            'Tirunelveli',                'structural');
