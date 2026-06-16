-- Silver: District name mapping (reference table)
-- Maps pincode directory district names → NFHS-5 district names
-- Source: Manual (derived from ADR-006 investigation of 1,554 lost facilities)
-- Output: workspace.facilitylens.district_name_mapping
--
-- This recovers ~1,200 facilities that would otherwise lose health data
-- due to naming differences between the pincode directory and NFHS-5.
--
-- Categories:
--   renamed: City was renamed after NFHS-5 survey (2019-21)
--   spelling: Same place, different transliteration
--   format: Same place, different abbreviation/numbering style
--   new_district: District created after NFHS-5 — no health data exists

CREATE OR REPLACE TABLE workspace.facilitylens.district_name_mapping (
  pincode_district STRING,
  pincode_state STRING,
  nfhs_district STRING,
  nfhs_state STRING,
  mapping_type STRING
);

INSERT INTO workspace.facilitylens.district_name_mapping VALUES
-- Renamed cities (post-NFHS-5)
('BENGALURU URBAN', 'KARNATAKA', 'BANGALORE', 'KARNATAKA', 'renamed'),
('BENGALURU RURAL', 'KARNATAKA', 'BANGALORE RURAL', 'KARNATAKA', 'renamed'),
('GURUGRAM', 'HARYANA', 'GURGAON', 'HARYANA', 'renamed'),
('PRAYAGRAJ', 'UTTAR PRADESH', 'ALLAHABAD', 'UTTAR PRADESH', 'renamed'),

-- Spelling / transliteration differences
('MEDCHAL MALKAJGIRI', 'TELANGANA', 'MEDCHAL-MALKAJGIRI', 'TELANGANA', 'spelling'),
('VISAKHAPATANAM', 'ANDHRA PRADESH', 'VISAKHAPATNAM', 'ANDHRA PRADESH', 'spelling'),
('DARJEELING', 'WEST BENGAL', 'DARJILING', 'WEST BENGAL', 'spelling'),
('HOWRAH', 'WEST BENGAL', 'HAORA', 'WEST BENGAL', 'spelling'),
('PASCHIM BARDHAMAN', 'WEST BENGAL', 'PASCHIM BARDDHAMAN', 'WEST BENGAL', 'spelling'),
('PURBA BARDHAMAN', 'WEST BENGAL', 'PURBA BARDDHAMAN', 'WEST BENGAL', 'spelling'),
('RAIGAD', 'MAHARASHTRA', 'RAIGARH', 'MAHARASTRA', 'spelling'),
('KANCHEEPURAM', 'TAMIL NADU', 'KANCHIPURAM', 'TAMIL NADU', 'spelling'),
('TIRUCHIRAPPALLI', 'TAMIL NADU', 'TIRUCHIRAPALLI', 'TAMIL NADU', 'spelling'),
('KOZHIKODE', 'KERALA', 'KOZHIKKODE', 'KERALA', 'spelling'),
('THIRUVANANTHAPURAM', 'KERALA', 'THIRUVANATHAPURAM', 'KERALA', 'spelling'),
('CHIKKABALLAPURA', 'KARNATAKA', 'CHIKKABALLAPUR', 'KARNATAKA', 'spelling'),
('BELAGAVI', 'KARNATAKA', 'BELGAUM', 'KARNATAKA', 'renamed'),
('KALABURAGI', 'KARNATAKA', 'GULBARGA', 'KARNATAKA', 'renamed'),
('MYSURU', 'KARNATAKA', 'MYSORE', 'KARNATAKA', 'renamed'),
('TUMAKURU', 'KARNATAKA', 'TUMKUR', 'KARNATAKA', 'renamed'),
('HUBBALLI DHARWAD', 'KARNATAKA', 'DHARWAD', 'KARNATAKA', 'renamed'),
('MANGALURU', 'KARNATAKA', 'DAKSHINA KANNADA', 'KARNATAKA', 'renamed'),
('BALLARI', 'KARNATAKA', 'BELLARY', 'KARNATAKA', 'renamed'),
('VIJAYAPURA', 'KARNATAKA', 'BIJAPUR', 'KARNATAKA', 'renamed'),
('SHIVAMOGGA', 'KARNATAKA', 'SHIMOGA', 'KARNATAKA', 'renamed'),

-- Format differences (number vs word, abbreviation)
('24 PARAGANAS NORTH', 'WEST BENGAL', 'NORTH TWENTY FOUR PARGANA', 'WEST BENGAL', 'format'),
('24 PARAGANAS SOUTH', 'WEST BENGAL', 'SOUTH TWENTY FOUR PARGANA', 'WEST BENGAL', 'format'),
('NORTH TWENTY FOUR PARGANAS', 'WEST BENGAL', 'NORTH TWENTY FOUR PARGANA', 'WEST BENGAL', 'format'),
('SOUTH TWENTY FOUR PARGANAS', 'WEST BENGAL', 'SOUTH TWENTY FOUR PARGANA', 'WEST BENGAL', 'format'),
('S.A.S NAGAR', 'PUNJAB', 'S.A.S. NAGAR', 'PUNJAB', 'format'),
('SAS NAGAR', 'PUNJAB', 'S.A.S. NAGAR', 'PUNJAB', 'format'),

-- Andhra Pradesh / Telangana reorganization
('RANGAREDDY', 'TELANGANA', 'RANGA REDDY', 'TELANGANA', 'spelling'),
('SANGAREDDY', 'TELANGANA', 'SANGAREDDI', 'TELANGANA', 'spelling'),
('YADADRI BHUVANAGIRI', 'TELANGANA', 'YADADRI BHONGIR', 'TELANGANA', 'spelling'),

-- Bihar
('KAIMUR', 'BIHAR', 'KAIMUR (BHABUA)', 'BIHAR', 'format'),
('PURBA CHAMPARAN', 'BIHAR', 'EAST CHAMPARAN', 'BIHAR', 'format'),
('PASHCHIM CHAMPARAN', 'BIHAR', 'WEST CHAMPARAN', 'BIHAR', 'format'),

-- Chhattisgarh
('BALOD', 'CHHATTISGARH', 'BALODABAZAR', 'CHHATTISGARH', 'spelling'),
('GARIYABAND', 'CHHATTISGARH', 'GARIABAND', 'CHHATTISGARH', 'spelling'),

-- Odisha
('BALESHWAR', 'ODISHA', 'BALASORE', 'ODISHA', 'spelling'),
('JAGATSINGHPUR', 'ODISHA', 'JAGATSINGHAPUR', 'ODISHA', 'spelling'),

-- Gujarat
('SABARKANTHA', 'GUJARAT', 'SABAR KANTHA', 'GUJARAT', 'format'),
('BANASKANTHA', 'GUJARAT', 'BANAS KANTHA', 'GUJARAT', 'format'),
('PANCHMAHALS', 'GUJARAT', 'PANCH MAHALS', 'GUJARAT', 'format'),
('KACHCHH', 'GUJARAT', 'KACHCHH', 'GUJARAT', 'spelling'),

-- Maharashtra (note: NFHS has typo MAHARASTRA)
('MUMBAI SUBURBAN', 'MAHARASHTRA', 'MUMBAI SUBURBAN', 'MAHARASTRA', 'spelling'),
('MUMBAI', 'MAHARASHTRA', 'MUMBAI', 'MAHARASTRA', 'spelling'),
('PUNE', 'MAHARASHTRA', 'PUNE', 'MAHARASTRA', 'spelling'),
('THANE', 'MAHARASHTRA', 'THANE', 'MAHARASTRA', 'spelling'),
('NAGPUR', 'MAHARASHTRA', 'NAGPUR', 'MAHARASTRA', 'spelling'),

-- New districts (no NFHS data exists — mapped to NULL to mark explicitly)
('NTR', 'ANDHRA PRADESH', NULL, NULL, 'new_district'),
('KAMRUP METRO', 'ASSAM', NULL, NULL, 'new_district'),
('KONASEEMA', 'ANDHRA PRADESH', NULL, NULL, 'new_district'),
('PALNADU', 'ANDHRA PRADESH', NULL, NULL, 'new_district'),
('ANAKAPALLI', 'ANDHRA PRADESH', NULL, NULL, 'new_district'),
('ALLURI SITHARAMA RAJU', 'ANDHRA PRADESH', NULL, NULL, 'new_district'),
('TIRUPATI', 'ANDHRA PRADESH', NULL, NULL, 'new_district'),
('ANNAMAYYA', 'ANDHRA PRADESH', NULL, NULL, 'new_district');
