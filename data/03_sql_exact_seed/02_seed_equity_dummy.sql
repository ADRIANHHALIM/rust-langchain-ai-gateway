-- =============================================================================
-- SocioCrawlerMiner vNext — Equity Edition
-- Phase 0: Dummy Seed Data (Customers, Policies, Claims, & RAG Registry)
-- NOTE: Synthetic test data only (NOT real customer PII).
-- =============================================================================

-- 1. Dummy Customers (Synthetic NIK & CIF)
INSERT INTO equity_customers (cif_number, nik, full_name, phone_number, email, segment, kyc_status)
VALUES
    ('CIF-EQ-000101', '3174011205880001', 'Budi Santoso',    '+6281200001001', 'budi.santoso@example.test',    'PRIORITY',  'VERIFIED'),
    ('CIF-EQ-000102', '3273022408920002', 'Siti Rahmawati',  '+6281200001002', 'siti.rahmawati@example.test',  'RETAIL',    'VERIFIED'),
    ('CIF-EQ-000103', '3578031501850003', 'Hendra Wijaya',   '+6281200001003', 'hendra.wijaya@example.test',   'CORPORATE', 'VERIFIED')
ON CONFLICT (nik) DO NOTHING;

-- 2. Dummy Insurance Policies
INSERT INTO equity_policies (
    policy_number, customer_id, customer_nik, product_code, product_name,
    policy_status, sum_assured, annual_premium, cashless_enabled, effective_date, maturity_date
)
SELECT
    'POL-EQ-2026-0001', id, nik, 'EQ-HEALTH-PLAT', 'Equity Health Care Platinum',
    'ACTIVE', 1500000000, 18500000, TRUE, '2025-01-15', '2035-01-15'
FROM equity_customers WHERE nik = '3174011205880001'
ON CONFLICT (policy_number) DO NOTHING;

INSERT INTO equity_policies (
    policy_number, customer_id, customer_nik, product_code, product_name,
    policy_status, sum_assured, annual_premium, cashless_enabled, effective_date, maturity_date
)
SELECT
    'POL-EQ-2026-0002', id, nik, 'EQ-LIFE-GOLD', 'Equity Life Protection Gold',
    'GRACE_PERIOD', 500000000, 7200000, FALSE, '2024-06-01', '2044-06-01'
FROM equity_customers WHERE nik = '3273022408920002'
ON CONFLICT (policy_number) DO NOTHING;

INSERT INTO equity_policies (
    policy_number, customer_id, customer_nik, product_code, product_name,
    policy_status, sum_assured, annual_premium, cashless_enabled, effective_date, maturity_date
)
SELECT
    'POL-EQ-2026-0003', id, nik, 'EQ-CORP-VIP', 'Equity Corporate Group Health VIP',
    'ACTIVE', 2500000000, 32000000, TRUE, '2026-01-01', '2027-01-01'
FROM equity_customers WHERE nik = '3578031501850003'
ON CONFLICT (policy_number) DO NOTHING;

-- 3. Dummy Claims
INSERT INTO equity_claims (
    claim_number, policy_id, policy_number, claim_type, hospital_name,
    claim_amount, approved_amount, claim_status, sla_deadline, notes
)
SELECT
    'CLM-EQ-2026-9001', id, policy_number, 'CASHLESS_INPATIENT', 'RS Pondok Indah Jakarta',
    42500000, 42500000, 'APPROVED', NOW() + INTERVAL '2 days',
    'Guarantee Letter diterbitkan otomatis sesuai SOP Klaim Kesehatan v2.4'
FROM equity_policies WHERE policy_number = 'POL-EQ-2026-0001'
ON CONFLICT (claim_number) DO NOTHING;

INSERT INTO equity_claims (
    claim_number, policy_id, policy_number, claim_type, hospital_name,
    claim_amount, approved_amount, claim_status, sla_deadline, notes
)
SELECT
    'CLM-EQ-2026-9002', id, policy_number, 'REIMBURSEMENT', 'RS Borromeus Bandung',
    8750000, 0, 'UNDER_REVIEW', NOW() + INTERVAL '5 days',
    'Menunggu verifikasi resume medis asli dan status grace period polis'
FROM equity_policies WHERE policy_number = 'POL-EQ-2026-0002'
ON CONFLICT (claim_number) DO NOTHING;

-- 4. Seed RAG Document Registry (Metadata untuk Phase 0)
INSERT INTO rag_documents (doc_code, title, category, source_path, version, effective_date, expiry_date, metadata)
VALUES
    (
        'SOP-CLM-HLT-2026-01',
        'SOP Klaim Kesehatan Equity Life & Assurance (Cashless & Reimbursement)',
        'MEMO_STATIC',
        'data/01_memo_static/sop_klaim_kesehatan_equity.md',
        '2.4',
        '2026-01-01',
        NULL,
        '{"department": "Claims Operations", "mandatory_citation": true}'::jsonb
    ),
    (
        'SE-PROMO-CL-Q4-2026',
        'Surat Edaran Promo Cashless & Upgrade Kamar Q4 2026',
        'RAG_DYNAMIC',
        'data/02_rag_dynamic/se_promo_cashless_q4_2026.md',
        '1.0',
        '2026-10-01',
        '2026-12-31',
        '{"department": "Product & Marketing", "campaign_code": "CASHLESS-Q4-2026"}'::jsonb
    )
ON CONFLICT (doc_code) DO NOTHING;
