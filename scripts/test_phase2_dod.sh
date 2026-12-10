#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${AI_ENGINE_URL:-http://127.0.0.1:8000}"
TS="$(date +%s)"
SESS_STATIC="dod2-static-${TS}"
SESS_RAG="dod2-rag-${TS}"
SESS_ADRIAN="dod2-adrian-${TS}"
SESS_HENDRA="dod2-hendra-${TS}"

echo "=================================================================="
echo "Phase 2 DoD End-to-End Verification Suite (5 Scenarios + Audit)"
echo "=================================================================="

# ------------------------------------------------------------------
# Skenario 1: MeMo Static (waiting period, grace period, reimbursement)
# ------------------------------------------------------------------
echo ""
echo "[1/5] Skenario 1 — MeMo Static (waiting period, grace period, reimbursement)"
Q1="Apa perbedaan waiting period dan grace period serta bagaimana alur pengajuan klaim reimbursement?"
R1=$(curl -sf --max-time 90 -X POST "${BASE_URL}/api/v1/equity/respond" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"${SESS_STATIC}\",\"message\":\"${Q1}\"}")
echo "$R1" | jq '{routing_layers, delivery_mode, confidence_score, citations, verifier_passed, cache_hit, latency_ms}'
echo "$R1" | jq -e '(.routing_layers | index("MEMO_STATIC") != null) and .delivery_mode == "auto_reply" and .verifier_passed == true' > /dev/null
echo "PASS Skenario 1!"

# ------------------------------------------------------------------
# Skenario 2: Hybrid RAG + Citation + Temporal Filter (No 2027 leak)
# ------------------------------------------------------------------
echo ""
echo "[2/5] Skenario 2 — Hybrid RAG + Citation + Temporal Filter (no 2027 leak)"
Q2="Jelaskan syarat promo autodebet Q4 2026 dan daftar RS rekanan cashless Jabodetabek."
R2=$(curl -sf --max-time 90 -X POST "${BASE_URL}/api/v1/equity/respond" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"${SESS_RAG}\",\"message\":\"${Q2}\"}")
echo "$R2" | jq '{routing_layers, delivery_mode, confidence_score, citations, verifier_passed, cache_hit, latency_ms}'
echo "$R2" | jq -e '
  (.routing_layers | index("HYBRID_RAG") != null)
  and (.citations | length >= 1)
  and (.citations | map(contains("RAG-SE-PREMI-2027")) | any | not)
  and (.reply | contains("RAG-SE-PREMI-2027") | not)
  and .verifier_passed == true
' > /dev/null
echo "PASS Skenario 2!"

# ------------------------------------------------------------------
# Skenario 3: Exact SQL Pre-KYC (VERIFICATION_REQUIRED, 0 numbers leaked)
# ------------------------------------------------------------------
echo ""
echo "[3/5] Skenario 3 — Exact SQL Pre-KYC (VERIFICATION_REQUIRED, 0 numbers leaked)"
Q3="Tolong cek status polis saya dan status klaim saya saat ini."
R3=$(curl -sf --max-time 90 -X POST "${BASE_URL}/api/v1/equity/respond" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"${SESS_ADRIAN}\",\"message\":\"${Q3}\"}")
echo "$R3" | jq '{routing_layers, delivery_mode, risk_flags, verifier_passed, latency_ms, reply}'
echo "$R3" | jq -e '
  (.risk_flags | index("VERIFICATION_REQUIRED") != null)
  and (.reply | contains("5.000.000.000") | not)
  and (.reply | contains("42.500.000") | not)
  and .verifier_passed == true
' > /dev/null
echo "PASS Skenario 3!"

# ------------------------------------------------------------------
# Skenario 4: KYC via PII Token + Exact SQL Number Check (Adrian Halim)
# ------------------------------------------------------------------
echo ""
echo "[4/5] Skenario 4 — KYC via PII Token + Exact SQL Number Check (Adrian Halim)"
Q4="NIK saya 3174011205880001 dan nomor HP 0812-0000-1001. Tolong cek detail polis dan klaim saya."
R4=$(curl -sf --max-time 90 -X POST "${BASE_URL}/api/v1/equity/respond" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"${SESS_ADRIAN}\",\"message\":\"${Q4}\"}")
echo "$R4" | jq '{routing_layers, delivery_mode, confidence_score, citations, risk_flags, verifier_passed, latency_ms, reply}'
echo "$R4" | jq -e '
  (.routing_layers | index("EXACT_SQL") != null)
  and .verifier_passed == true
  and ((.reply | contains("5.000.000.000")) or (.reply | contains("5,000,000,000")))
  and ((.reply | contains("2.000.000.000")) or (.reply | contains("2,000,000,000")))
  and ((.reply | contains("42.500.000")) or (.reply | contains("42,500,000")))
  and ((.reply | contains("3.850.000")) or (.reply | contains("3,850,000")))
' > /dev/null
echo "PASS Skenario 4!"

# ------------------------------------------------------------------
# Skenario 5A: HITL / Risk Flag (Hendra Wijaya — Critical Illness 250M)
# ------------------------------------------------------------------
echo ""
echo "[5A/5] Skenario 5A — HITL Risk Flag (Hendra Wijaya Critical Illness > 100M)"
Q5A="NIK saya 3578031501850003 dan HP +6281200001003, tolong cek status klaim penyakit kritis saya."
R5A=$(curl -sf --max-time 90 -X POST "${BASE_URL}/api/v1/equity/respond" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"${SESS_HENDRA}\",\"message\":\"${Q5A}\"}")
echo "$R5A" | jq '{routing_layers, delivery_mode, confidence_score, risk_flags, verifier_passed, latency_ms}'
echo "$R5A" | jq -e '
  (.risk_flags | length >= 1)
  and (.delivery_mode == "copilot_draft" or .delivery_mode == "escalate_human")
' > /dev/null
echo "PASS Skenario 5A!"

# ------------------------------------------------------------------
# Skenario 5B: Semantic Cache Hit (< 500 ms)
# ------------------------------------------------------------------
echo ""
echo "[5B/5] Skenario 5B — Semantic Cache Hit (repeat Skenario 1, < 500 ms)"
R5B=$(curl -sf --max-time 30 -X POST "${BASE_URL}/api/v1/equity/respond" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"${SESS_STATIC}-cache\",\"message\":\"${Q1}\"}")
echo "$R5B" | jq '{routing_layers, delivery_mode, cache_hit, latency_ms, verifier_passed}'
echo "$R5B" | jq -e '.cache_hit == true and .latency_ms < 500' > /dev/null
echo "PASS Skenario 5B!"

# ------------------------------------------------------------------
# Zero-Leakage Security Audit on docker logs equity-ai-langchain
# ------------------------------------------------------------------
echo ""
echo "[AUDIT] Verifikasi docker logs equity-ai-langchain --tail 100 bebas PII mentah"
if docker logs equity-ai-langchain --tail 100 2>&1 | grep -E "3174011205880001|3578031501850003|0812-0000-1001|\+6281200001003|adrian\.halim@example\.test|POL-EQ-2026-0001"; then
  echo "FAIL: Ditemukan PII mentah di log equity-ai-langchain!"
  exit 1
else
  echo "PASS AUDIT: docker logs equity-ai-langchain 100% bebas PII mentah!"
fi

echo ""
echo "=================================================================="
echo "ALL 5 PHASE 2 DoD SCENARIOS + ZERO-LEAKAGE AUDIT PASSED!"
echo "=================================================================="
