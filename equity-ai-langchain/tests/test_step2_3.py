"""Unit tests for Step 2.3: Redis Semantic Cache & Deterministic Grounding Verifier."""

from __future__ import annotations

import pytest

from app.semantic_cache import RedisSemanticCache, cosine_similarity, is_cacheable
from app.verifier import normalize_idr_amounts, verify_response


class _FakeRedis:
    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    async def keys(self, pattern: str) -> list[str]:
        prefix = pattern.rstrip("*")
        return [k for k in self._store if k.startswith(prefix)]

    async def get(self, key: str) -> str | None:
        return self._store.get(key)

    async def setex(self, key: str, ttl: int, value: str) -> bool:
        self._store[key] = value
        return True


def test_rupiah_number_normalization() -> None:
    text = (
        "UP polis Rp 5.000.000.000, premi tahunan Rp 24,5 juta, "
        "klaim dibayar 42,500,000 dan reimbursement Rp 3.850.000 (maksimal 2 miliar)."
    )
    nums = normalize_idr_amounts(text)
    assert 5_000_000_000 in nums
    assert 24_500_000 in nums
    assert 42_500_000 in nums
    assert 3_850_000 in nums
    assert 2_000_000_000 in nums


def test_verifier_detects_hallucinated_sql_numbers() -> None:
    sql_data = {
        "policies": [{"sum_assured": 5_000_000_000, "annual_premium": 24_500_000}],
        "claims": [{"claim_amount": 42_500_000, "approved_amount": 42_500_000}],
    }

    # Exact match -> verifier passes, auto_reply
    ok_res = verify_response(
        reply_text="Polis Anda memiliki UP Rp 5.000.000.000 dengan klaim dibayar Rp 42.500.000.",
        routing_layers=["EXACT_SQL"],
        exact_sql_data=sql_data,
    )
    assert ok_res.verifier_passed is True
    assert ok_res.fabricated_numbers == []
    assert ok_res.delivery_mode == "auto_reply"

    # Fabricated number Rp 99.000.000 -> verifier FAILS & never auto_reply
    bad_res = verify_response(
        reply_text="Klaim Anda sebesar Rp 99.000.000 telah disetujui.",
        routing_layers=["EXACT_SQL"],
        exact_sql_data=sql_data,
    )
    assert bad_res.verifier_passed is False
    assert 99_000_000 in bad_res.fabricated_numbers
    assert bad_res.delivery_mode != "auto_reply"


def test_verifier_rag_citations_and_hitl_modes() -> None:
    rag_chunks = [
        {"doc_code": "RAG-PROMO-AD-Q4-2026", "citation_label": "[RAG-PROMO-AD-Q4-2026, Hal. 1]", "content": "Cashback 5%"},
    ]

    # Valid citation -> auto_reply
    good = verify_response(
        reply_text="Promo autodebet memberikan cashback hingga 5% [RAG-PROMO-AD-Q4-2026, Hal. 1].",
        routing_layers=["HYBRID_RAG"],
        rag_chunks=rag_chunks,
    )
    assert good.verifier_passed is True
    assert good.delivery_mode == "auto_reply"
    assert "[RAG-PROMO-AD-Q4-2026, Hal. 1]" in good.citations

    # Missing citation -> fails & downgrades
    missing = verify_response(
        reply_text="Promo autodebet memberikan cashback hingga 5% tanpa sitasi.",
        routing_layers=["HYBRID_RAG"],
        rag_chunks=rag_chunks,
    )
    assert missing.verifier_passed is False
    assert missing.delivery_mode != "auto_reply"

    # Risk flag -> copilot_draft
    risk = verify_response(
        reply_text="Klaim Anda sedang direview oleh Senior Claims Analyst.",
        routing_layers=["EXACT_SQL"],
        exact_sql_data={"claims": [{"claim_amount": 250_000_000, "approved_amount": 0}]},
        upstream_risk_flags=["HIGH_VALUE_CLAIM_GT_100M"],
        hitl_escalation_required=True,
    )
    assert risk.delivery_mode == "copilot_draft"

    # KYC locked -> escalate_human
    locked = verify_response(
        reply_text="Verifikasi dikunci setelah 3x gagal.",
        routing_layers=["KYC"],
        kyc_locked=True,
    )
    assert locked.delivery_mode == "escalate_human"


@pytest.mark.asyncio
async def test_semantic_cache_bypass_pii_and_cosine_hit() -> None:
    # Must bypass PII tokens & Exact SQL layers
    assert is_cacheable("Cek polis NIK <PII_NIK_01>") is False
    assert is_cacheable("Bagaimana syarat klaim?", routing_layers=["EXACT_SQL"]) is False
    assert is_cacheable("Apa perbedaan waiting period dan grace period?", routing_layers=["MEMO_STATIC"]) is True

    fake_redis = _FakeRedis()
    cache = RedisSemanticCache(redis_client=fake_redis, similarity_threshold=0.96)

    emb1 = [1.0, 0.0, 0.0, 0.0]
    emb_near = [0.99, 0.14, 0.0, 0.0]  # cosine ~ 0.9901 >= 0.96
    emb_far = [0.0, 1.0, 0.0, 0.0]     # cosine = 0.0

    assert cosine_similarity(emb1, emb_near) >= 0.96

    stored = await cache.store(
        tokenized_text="Apa perbedaan waiting period dan grace period?",
        query_embedding=emb1,
        routing_layers=["MEMO_STATIC"],
        payload={"reply": "Waiting period adalah masa tunggu...", "tokenized_reply": "Waiting period..."},
    )
    assert stored is True

    # PII query must NOT be stored
    not_stored = await cache.store(
        tokenized_text="Cek polis <PII_NIK_01>",
        query_embedding=emb1,
        routing_layers=["MEMO_STATIC"],
        payload={"reply": "Halo"},
    )
    assert not_stored is False

    hit = await cache.lookup("Jelaskan beda waiting period dan grace period", emb_near)
    assert hit is not None
    assert hit["cache_similarity"] >= 0.96

    miss = await cache.lookup("Daftar RS di Jepang", emb_far)
    assert miss is None
