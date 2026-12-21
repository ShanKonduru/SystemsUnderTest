-- Harbor Mutual Claims - reference data (DESIGN.md sections 5.1 and 10)
--
-- All names are fictional. INSERT OR IGNORE makes this safe to re-run: it adds
-- missing rows but never overwrites rows the services have changed (for example
-- a patient's deductible). Use Setup-Db.ps1 -Reset for a clean database.
--
-- Field widths follow the message contracts (section 4): payer_code <= 8,
-- plan_code <= 8, patient_id <= 16, npi = 10, cpt_code = 5.

-- ---------------------------------------------------------------------------
-- Plans: coinsurance in basis points (2000 = 20%), copay in cents
-- ---------------------------------------------------------------------------
INSERT OR IGNORE INTO payer_plans (plan_code, payer_code, coinsurance_bps, copay_cents) VALUES
    ('PA-PPO', 'PAYER-A',     2000, 2500),   -- section 10 worked example: 20%, $25.00
    ('PA-HMO', 'PAYER-A',     1000, 1500),
    ('PB-PPO',  'PAYER-B',    3000, 2000),
    ('PB-HMO',  'PAYER-B',    1500, 3000),
    ('GB-PARTB',    'GOVT-B', 2000,    0),
    ('SELF',     'SELF',    10000,    0);   -- self-pay: the patient owes everything

-- ---------------------------------------------------------------------------
-- Patients: dates YYYYMMDD, deductible in cents
-- ---------------------------------------------------------------------------
INSERT OR IGNORE INTO patients
    (patient_id, name, dob, payer_code, plan_code, coverage_start, coverage_end, deductible_remaining_cents) VALUES
    ('P-1001', 'Avery Lindqvist',  '19850314', 'PAYER-A',     'PA-PPO', '20260101', '20271231',   5000),  -- section 10 example
    ('P-1002', 'Jordan Okafor',    '19720829', 'PAYER-A',     'PA-HMO', '20250101', '20271231',      0),  -- deductible already met
    ('P-1003', 'Morgan Castellano','19900107', 'PAYER-B',    'PB-PPO',  '20250101', '20271231', 100000),  -- large deductible
    ('P-1004', 'Riley Tanaka',     '19560611', 'GOVT-B', 'GB-PARTB',    '20250101', '20271231',  25700),
    ('P-1005', 'Casey Moreau',     '20010222', 'SELF',     'SELF',     '20250101', '20271231',      0),  -- self-pay
    ('P-1006', 'Quinn Adeyemi',    '19681130', 'PAYER-A',     'PA-PPO', '20240101', '20251231',  50000),  -- V003: coverage ended
    ('P-1007', 'Sasha Novak',      '19790705', 'PAYER-B',    'PB-HMO',  '20280101', '20281231',  20000),  -- V003: coverage not started
    ('P-1008', 'Drew Halvorsen',   '19930418', 'PAYER-B',    'PB-HMO',  '20250101', '20271231',  15000);

-- ---------------------------------------------------------------------------
-- Providers: 10-digit NPIs with valid check digits
-- ---------------------------------------------------------------------------
INSERT OR IGNORE INTO providers (npi, name, active) VALUES
    ('1234567893', 'Lakeside Family Medicine',   1),  -- section 10 example
    ('1245319599', 'Northgate Internal Medicine', 1),
    ('1679576722', 'Riverbend Diagnostics Lab',  1),
    ('1003000126', 'Old Mill Clinic (closed)',   0);  -- V004: inactive

-- ---------------------------------------------------------------------------
-- Fee schedule: allowed amount per unit, in cents.
-- Gaps are deliberate: CPT 99999 is never covered, and PAYER-B does not cover 93000
-- (both trigger V005). SELF has no rows; the Validator skips V005 for SELF.
-- ---------------------------------------------------------------------------
INSERT OR IGNORE INTO fee_schedule (payer_code, cpt_code, allowed_amount_cents) VALUES
    ('PAYER-A',     '99212',  8500),
    ('PAYER-A',     '99213', 12000),   -- section 10 example: $120.00
    ('PAYER-A',     '99214', 17500),
    ('PAYER-A',     '99215', 24000),
    ('PAYER-A',     '36415',  1200),
    ('PAYER-A',     '80053',  2400),
    ('PAYER-A',     '71046',  6500),
    ('PAYER-A',     '93000',  3000),
    ('PAYER-B',    '99212',  8000),
    ('PAYER-B',    '99213', 11500),
    ('PAYER-B',    '99214', 16800),
    ('PAYER-B',    '99215', 23000),
    ('PAYER-B',    '36415',  1000),
    ('PAYER-B',    '80053',  2200),
    ('PAYER-B',    '71046',  6000),
    ('GOVT-B', '99212',  5700),
    ('GOVT-B', '99213',  9200),
    ('GOVT-B', '99214', 13000),
    ('GOVT-B', '99215', 18300),
    ('GOVT-B', '36415',   300),
    ('GOVT-B', '80053',  1100),
    ('GOVT-B', '71046',  2900),
    ('GOVT-B', '93000',  1700);
