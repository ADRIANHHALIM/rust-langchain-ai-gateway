"""Deterministic Post-Generation Grounding, Citation, & Exact Number Verifier."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

CITATION_RE = re.compile(r"\[([A-Z0-9_-]+),\s*Hal\.\s*(\d+)\]")

# Matches "Rp 5.000.000.000", "Rp5,000,000,000", "Rp 42,5 juta", "Rp 5 miliar", "5.000.000.000"
RUPIAH_SCALE_RE = re.compile(
    r"(?i)(?:rp\.?\s*)?(\d+(?:[.,]\d+)?)\s*(juta|jt|miliar|milyar|m|ribu|rb)\b"
)
RUPIAH_EXACT_RE = re.compile(
    r"(?i)(?:rp\.?\s*)(\d{1,3}(?:[.,]\d{3})+|\d{6,})(?![.,]\d)"
)
BARE_LARGE_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(\d{1,3}(?:[.,]\d{3}){2,})(?![A-Za-z0-9_-])"
)

CRITICAL_ESCALATION_FLAGS = {
    "KYC_LOCKED",
    "FRAUD_ALERT",
    "EMERGENCY_EVACUATION",
    "IDOR_BLOCKED",
}

SCALE_MULTIPLIERS = {
    "ribu": 1_000,
    "rb": 1_000,
    "juta": 1_000_000,
    "jt": 1_000_000,
    "miliar": 1_000_000_000,
    "milyar": 1_000_000_000,
    "m": 1_000_000_000,
}


def normalize_idr_amounts(text: str) -> set[int]:
    """Extract and normalize all Rupiah/large monetary amounts from text into integer IDR."""
    amounts: set[int] = set()
    consumed_spans: list[tuple[int, int]] = []

    # 1. Scaled numbers ("Rp 42,5 juta", "5 miliar", "3,85 juta")
    for m in RUPIAH_SCALE_RE.finditer(text):
        num_str = m.group(1).replace(",", ".")
        unit = m.group(2).lower()
        try:
            val = int(round(float(num_str) * SCALE_MULTIPLIERS[unit]))
            if val >= 100_000:
                amounts.add(val)
                consumed_spans.append((m.start(), m.end()))
        except ValueError:
            continue

    def _overlaps(s: int, e: int) -> bool:
        return any(not (e <= cs or s >= ce) for cs, ce in consumed_spans)

    # 2. Explicit Rp formatted numbers ("Rp 5.000.000.000", "Rp 42,500,000", "Rp 3850000")
    for m in RUPIAH_EXACT_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        digits = re.sub(r"[.,]", "", m.group(1))
        if digits.isdigit():
            val = int(digits)
            if val >= 100_000:
                amounts.add(val)
                consumed_spans.append((m.start(), m.end()))

    # 3. Bare multi-group formatted numbers ("5.000.000.000", "42,500,000")
    for m in BARE_LARGE_NUM_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        digits = re.sub(r"[.,]", "", m.group(1))
        if digits.isdigit():
            val = int(digits)
            if val >= 100_000:
                amounts.add(val)

    return amounts


def extract_citations(text: str) -> list[str]:
    """Extract normalized [DOC_CODE, Hal. X] citations from LLM output."""
    found: list[str] = []
    for m in CITATION_RE.finditer(text):
        label = f"[{m.group(1)}, Hal. {m.group(2)}]"
        if label not in found:
            found.append(label)
    return found


def collect_allowed_sql_numbers(exact_sql_data: dict[str, Any] | None) -> set[int]:
    """Collect all exact monetary integers present in Rust Exact SQL responses."""
    allowed: set[int] = set()
    if not exact_sql_data:
        return allowed

    for pol in exact_sql_data.get("policies") or []:
        for k in ("sum_assured", "annual_premium"):
            if isinstance(pol.get(k), (int, float)):
                allowed.add(int(pol[k]))

    for clm in exact_sql_data.get("claims") or []:
        for k in ("claim_amount", "approved_amount"):
            if isinstance(clm.get(k), (int, float)):
                allowed.add(int(clm[k]))
        if isinstance(clm.get("notes"), str):
            allowed |= normalize_idr_amounts(clm["notes"])

    return allowed


@dataclass
class VerificationResult:
    verifier_passed: bool
    confidence_score: float
    delivery_mode: str  # auto_reply | copilot_draft | escalate_human
    citations: list[str] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fabricated_numbers: list[int] = field(default_factory=list)


def verify_response(
    reply_text: str,
    routing_layers: list[str],
    rag_chunks: list[dict[str, Any]] | None = None,
    memo_doc_codes: list[str] | None = None,
    exact_sql_data: dict[str, Any] | None = None,
    upstream_risk_flags: list[str] | None = None,
    hitl_escalation_required: bool = False,
    kyc_locked: bool = False,
    verification_required: bool = False,
) -> VerificationResult:
    """Verify citations and exact numbers, compute confidence_score, and decide delivery_mode."""
    layers = {l.upper() for l in routing_layers}
    citations = extract_citations(reply_text)
    warnings: list[str] = []
    fabricated: list[int] = []
    risk_flags = list(dict.fromkeys(upstream_risk_flags or []))

    if kyc_locked and "KYC_LOCKED" not in risk_flags:
        risk_flags.append("KYC_LOCKED")

    # Base confidence starts high for deterministic grounded pipelines
    confidence = 0.96
    verifier_passed = True

    # 1. Citation Verification for HYBRID_RAG
    valid_rag_codes = {ch["doc_code"] for ch in (rag_chunks or []) if "doc_code" in ch}
    valid_memo_codes = set(memo_doc_codes or [])
    all_valid_codes = valid_rag_codes | valid_memo_codes

    if "HYBRID_RAG" in layers and rag_chunks:
        rag_cited = [c for c in citations if any(c.startswith(f"[{code},") for code in valid_rag_codes)]
        if not rag_cited:
            verifier_passed = False
            warnings.append("Missing valid [DOC_CODE, Hal. X] citation matching retrieved HYBRID_RAG chunks.")
            confidence -= 0.16

    if "MEMO_STATIC" in layers and valid_memo_codes and not citations:
        warnings.append("No explicit [DOC_CODE, Hal. X] citation found for MEMO_STATIC response.")
        confidence -= 0.03

    # Flag any fabricated doc code not present in supplied context
    if all_valid_codes:
        for c in citations:
            m = CITATION_RE.match(c)
            if m and m.group(1) not in all_valid_codes:
                verifier_passed = False
                warnings.append(f"Citation references unretrieved document: {c}")
                confidence -= 0.18

    # 2. Exact SQL Number Verification (Zero-Tolerance for Fabricated Numbers)
    if "EXACT_SQL" in layers and not verification_required:
        allowed_nums = collect_allowed_sql_numbers(exact_sql_data)
        # Also allow numbers explicitly present in retrieved RAG/MeMo context if hybrid
        context_nums: set[int] = set()
        for ch in rag_chunks or []:
            context_nums |= normalize_idr_amounts(ch.get("content", ""))
        allowed_all = allowed_nums | context_nums

        output_nums = normalize_idr_amounts(reply_text)
        for num in sorted(output_nums):
            if num not in allowed_all:
                fabricated.append(num)

        if fabricated:
            verifier_passed = False
            warnings.append(f"Unverified monetary figures detected in EXACT_SQL output: {fabricated}")
            confidence -= 0.30

        # If verification_required was false and we have policies/claims, add exact_sql citation
        if exact_sql_data:
            if exact_sql_data.get("policies") and "exact_sql:equity_policies" not in citations:
                citations.append("exact_sql:equity_policies")
            if exact_sql_data.get("claims") and "exact_sql:equity_claims" not in citations:
                citations.append("exact_sql:equity_claims")

    # 3. Pre-KYC Zero-Leakage Check
    if verification_required:
        leaked_nums = normalize_idr_amounts(reply_text)
        if leaked_nums:
            verifier_passed = False
            fabricated.extend(sorted(leaked_nums))
            warnings.append("Monetary figures leaked during VERIFICATION_REQUIRED response.")
            confidence -= 0.35

    # 4. Risk / HITL Confidence Adjustments
    if hitl_escalation_required or risk_flags:
        confidence = min(confidence, 0.85)

    confidence = round(max(0.0, min(0.99, confidence)), 4)

    # 5. Deterministic Delivery Mode Gate
    has_critical_flag = any(f in CRITICAL_ESCALATION_FLAGS for f in risk_flags)
    if kyc_locked or has_critical_flag or confidence < 0.75:
        delivery_mode = "escalate_human"
    elif (
        not verifier_passed
        or hitl_escalation_required
        or bool(risk_flags)
        or bool(warnings)
        or confidence < 0.92
    ):
        delivery_mode = "copilot_draft"
    else:
        delivery_mode = "auto_reply"

    return VerificationResult(
        verifier_passed=verifier_passed,
        confidence_score=confidence,
        delivery_mode=delivery_mode,
        citations=citations,
        risk_flags=risk_flags,
        warnings=warnings,
        fabricated_numbers=fabricated,
    )
