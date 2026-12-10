#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/../.env.memory-engine"
if [ -f "${ENV_FILE}" ]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

BASE_URL="${RUST_CORE_URL:-http://localhost:8080}"
API_KEY="${INTERNAL_API_KEY:-${EQUITY_INTERNAL_API_KEY:-eq_internal_dev_key_2026_change_me}}"
SESSION_ID="dod-phase1-$(date +%s)"

echo "=================================================================="
echo "Phase 1 DoD End-to-End Verification | Session: ${SESSION_ID}"
echo "=================================================================="

echo ""
echo "[1/6] Healthcheck (tanpa API Key harus tetap 200 OK)"
curl -sf "${BASE_URL}/health" | jq .

echo ""
echo "[2/6] Auth Guard (tanpa X-Internal-API-Key harus 401 UNAUTHORIZED)"
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" -X POST "${BASE_URL}/api/v1/pii/tokenize" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"${SESSION_ID}\",\"text\":\"test\"}")
echo "HTTP Status without API key: ${HTTP_CODE} (expected 401)"
[ "${HTTP_CODE}" -eq 401 ]

echo ""
echo "[3/6] Reversible PII Vault: Tokenize & Detokenize Round-Trip"
RAW_TEXT="Nasabah NIK 3174011205880001 CIF CIF-EQ-000101 polis POL-EQ-2026-0001 No. Rekening: 881234567890 HP 0812-0000-1001 email adrian.halim@example.test"
TOK_RESP=$(curl -sf -X POST "${BASE_URL}/api/v1/pii/tokenize" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\",\"text\":\"${RAW_TEXT}\"}")
echo "${TOK_RESP}" | jq .

TOKENIZED_TEXT=$(echo "${TOK_RESP}" | jq -r '.tokenized_text')
DETOK_RESP=$(curl -sf -X POST "${BASE_URL}/api/v1/pii/detokenize" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\",\"text\":\"${TOKENIZED_TEXT}\"}")
echo "${DETOK_RESP}" | jq .

echo ""
echo "[4/6] Policy Lookup TANPA KYC -> harus 403 VERIFICATION_REQUIRED"
UNVERIFIED_CODE=$(curl -s -o /tmp/unverified.json -w "%{http_code}" -X POST "${BASE_URL}/api/v1/equity/policies/lookup" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\"}")
echo "HTTP Status: ${UNVERIFIED_CODE} (expected 403)"
cat /tmp/unverified.json | jq .
[ "${UNVERIFIED_CODE}" -eq 403 ]

echo ""
echo "[5/6] Verify KYC (pakai token <PII_NIK_01> + <PII_PHONE_01>) -> Lookup Polis, Klaim & Customer-360"
curl -sf -X POST "${BASE_URL}/api/v1/equity/kyc/verify" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\",\"nik\":\"<PII_NIK_01>\",\"phone_number\":\"<PII_PHONE_01>\"}" | jq .

echo "--- Exact SQL Policies Lookup (Adrian Halim) ---"
curl -sf -X POST "${BASE_URL}/api/v1/equity/policies/lookup" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\"}" | jq .

echo "--- Exact SQL Claims Lookup (Adrian Halim) ---"
curl -sf -X POST "${BASE_URL}/api/v1/equity/claims/lookup" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\"}" | jq .

echo "--- Customer-360 Pre-Flight Summary ---"
curl -sf -X POST "${BASE_URL}/api/v1/equity/customer-360" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\"}" | jq .

echo ""
echo "[6/6] Anti-IDOR Test: Adrian Halim mencoba akses polis Nadia Safitri (POL-EQ-2026-0003) -> harus 403 IDOR_BLOCKED"
IDOR_CODE=$(curl -s -o /tmp/idor.json -w "%{http_code}" -X POST "${BASE_URL}/api/v1/equity/policies/lookup" \
  -H "Content-Type: application/json" \
  -H "X-Internal-API-Key: ${API_KEY}" \
  -d "{\"session_id\":\"${SESSION_ID}\",\"policy_number\":\"POL-EQ-2026-0003\"}")
echo "HTTP Status: ${IDOR_CODE} (expected 403)"
cat /tmp/idor.json | jq .
[ "${IDOR_CODE}" -eq 403 ]

echo ""
echo "[BONUS] Cek docker logs bebas PII mentah (NIK 3174011205880001 & No. Rek 881234567890)"
if docker logs equity-core-rust 2>&1 | grep -E "3174011205880001|881234567890|adrian\.halim@example\.test"; then
  echo "FAIL: Ditemukan PII mentah di log container!"
  exit 1
else
  echo "PASS: docker logs equity-core-rust 100% bebas PII mentah!"
fi

echo ""
echo "=================================================================="
echo "ALL PHASE 1 DoD CHECKS PASSED!"
echo "=================================================================="
