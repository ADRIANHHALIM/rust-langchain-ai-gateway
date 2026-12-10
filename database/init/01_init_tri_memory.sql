-- =============================================================================
-- SocioCrawlerMiner vNext — Equity Edition
-- Phase 0: Tri-Memory Schema Initialization (pgvector + Exact SQL + HITL Audit)
-- Database: equity_ai | Owner: equity_admin
-- =============================================================================

-- 1. Extensions
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- =============================================================================
-- LAYER 1 & 2: DYNAMIC RAG MEMORY (Hybrid pgvector 1024-dim BGE-M3 + BM25 FTS)
-- =============================================================================
CREATE TABLE IF NOT EXISTS rag_documents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_code        VARCHAR(100) UNIQUE NOT NULL,
    title           TEXT NOT NULL,
    category        VARCHAR(50) NOT NULL, -- 'MEMO_STATIC' | 'RAG_DYNAMIC' | 'PROMO' | 'SOP'
    source_path     TEXT NOT NULL,
    version         VARCHAR(32) NOT NULL DEFAULT '1.0',
    effective_date  DATE,
    expiry_date     DATE,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rag_chunks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id     UUID NOT NULL REFERENCES rag_documents(id) ON DELETE CASCADE,
    chunk_index     INT NOT NULL,
    section_title   TEXT,
    content         TEXT NOT NULL,
    citation_label  VARCHAR(150) NOT NULL,
    embedding       vector(1024), -- BGE-M3 dense vector dimension
    tsv             tsvector GENERATED ALWAYS AS (to_tsvector('indonesian', content)) STORED,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_rag_chunks_tsv ON rag_chunks USING GIN (tsv);
CREATE INDEX IF NOT EXISTS idx_rag_chunks_embedding ON rag_chunks USING hnsw (embedding vector_cosine_ops);

-- =============================================================================
-- LAYER 3: EXACT SQL MEMORY (Banking / Insurance Core Records — Rust Only)
-- =============================================================================
CREATE TABLE IF NOT EXISTS equity_customers (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cif_number      VARCHAR(32) UNIQUE NOT NULL,
    nik             VARCHAR(16) UNIQUE NOT NULL,
    full_name       VARCHAR(150) NOT NULL,
    phone_number    VARCHAR(32),
    email           VARCHAR(150),
    segment         VARCHAR(50) NOT NULL DEFAULT 'RETAIL', -- RETAIL | PRIORITY | CORPORATE
    kyc_status      VARCHAR(30) NOT NULL DEFAULT 'VERIFIED',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS equity_policies (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    policy_number       VARCHAR(50) UNIQUE NOT NULL,
    customer_id         UUID NOT NULL REFERENCES equity_customers(id) ON DELETE RESTRICT,
    customer_nik        VARCHAR(16) NOT NULL,
    product_code        VARCHAR(50) NOT NULL,
    product_name        VARCHAR(150) NOT NULL,
    policy_status       VARCHAR(30) NOT NULL, -- ACTIVE | LAPSED | GRACE_PERIOD | CLAIMED
    sum_assured         BIGINT NOT NULL,      -- IDR
    annual_premium      BIGINT NOT NULL,      -- IDR
    cashless_enabled    BOOLEAN NOT NULL DEFAULT TRUE,
    effective_date      DATE NOT NULL,
    maturity_date       DATE NOT NULL,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_equity_policies_nik ON equity_policies (customer_nik);
CREATE INDEX IF NOT EXISTS idx_equity_policies_number ON equity_policies (policy_number);

CREATE TABLE IF NOT EXISTS equity_claims (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_number        VARCHAR(50) UNIQUE NOT NULL,
    policy_id           UUID NOT NULL REFERENCES equity_policies(id) ON DELETE RESTRICT,
    policy_number       VARCHAR(50) NOT NULL,
    claim_type          VARCHAR(50) NOT NULL, -- CASHLESS_INPATIENT | REIMBURSEMENT | CRITICAL_ILLNESS
    hospital_name       VARCHAR(150),
    claim_amount        BIGINT NOT NULL,
    approved_amount     BIGINT DEFAULT 0,
    claim_status        VARCHAR(40) NOT NULL, -- SUBMITTED | UNDER_REVIEW | APPROVED | REJECTED | PAID
    submitted_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sla_deadline        TIMESTAMPTZ,
    notes               TEXT
);

CREATE INDEX IF NOT EXISTS idx_equity_claims_policy ON equity_claims (policy_number);

-- =============================================================================
-- DURABLE HITL WORKFLOW & COMPLIANCE AUDIT TRAIL
-- =============================================================================
CREATE TABLE IF NOT EXISTS hitl_audit_logs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     VARCHAR(100) NOT NULL,
    session_id          VARCHAR(100) NOT NULL,
    masked_prompt       TEXT NOT NULL,
    ai_draft_response   TEXT,
    confidence_score    NUMERIC(5,4),
    citations           JSONB NOT NULL DEFAULT '[]'::jsonb,
    decision            VARCHAR(30) NOT NULL, -- AUTO_SENT | DRAFT_FOR_AGENT | ESCALATED | REJECTED
    agent_id            VARCHAR(100),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ai_audit_traces (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trace_id            VARCHAR(100) NOT NULL,
    session_id          VARCHAR(100) NOT NULL,
    event_type          VARCHAR(60) NOT NULL, -- KYC_VERIFY | EXACT_SQL_POLICIES | EXACT_SQL_CLAIMS | CUSTOMER_360 | PII_TOKENIZE | PII_DETOKENIZE
    actor_cif_token     VARCHAR(64),          -- Tokenized CIF only, NEVER raw PII
    outcome             VARCHAR(40) NOT NULL, -- OK | VERIFICATION_REQUIRED | KYC_FAILED | KYC_LOCKED | IDOR_BLOCKED | NOT_FOUND
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_audit_traces_trace_id ON ai_audit_traces (trace_id);
CREATE INDEX IF NOT EXISTS idx_ai_audit_traces_session_id ON ai_audit_traces (session_id);
