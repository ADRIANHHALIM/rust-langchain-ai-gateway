"""Unit tests for Step 2.1: Zero-Trust RustGatewayClient & MemoStaticLoader."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.memo_memory import MemoStaticLoader
from app.rust_client import RustGatewayClient


def test_memo_loader_loads_and_indexes_topics() -> None:
    data_dir = Path("/app/data/01_memo_static")
    if not data_dir.exists():
        data_dir = Path(__file__).resolve().parents[2] / "data" / "01_memo_static"

    loader = MemoStaticLoader(memo_dir=data_dir)
    assert len(loader.docs) >= 5

    # Waiting period + grace period + reimbursement must pull health & SOP docs
    docs = loader.select_relevant(
        "Apa perbedaan waiting period dan grace period serta alur reimbursement?",
        max_docs=3,
    )
    codes = {d.doc_code for d in docs}
    assert "MEMO-PROD-HLT-03" in codes or "MEMO-SOP-UWCLM-04" in codes
    assert any(c in codes for c in ("MEMO-SOP-UWCLM-04", "SOP-CLM-HLT-2026-01"))

    ctx = loader.format_context(docs)
    assert "DOKUMEN STATIS [" in ctx
    assert "Hal. 1]" in ctx


@pytest.mark.asyncio
async def test_rust_gateway_client_propagates_headers_and_contracts() -> None:
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "path": request.url.path,
                "api_key": request.headers.get("x-internal-api-key"),
                "trace_id": request.headers.get("x-trace-id"),
                "body": json.loads(request.content.decode("utf-8")),
            }
        )
        if request.url.path == "/api/v1/pii/tokenize":
            return httpx.Response(
                200,
                headers={"x-trace-id": "trace-abc"},
                json={"status": "ok", "tokenized_text": "NIK <PII_NIK_01>"},
            )
        if request.url.path == "/api/v1/equity/policies/lookup":
            return httpx.Response(
                403,
                headers={"x-trace-id": "trace-abc"},
                json={"status": "VERIFICATION_REQUIRED"},
            )
        return httpx.Response(
            200,
            headers={"x-trace-id": "trace-abc"},
            json={"status": "ok"},
        )

    transport = httpx.MockTransport(handler)
    client = RustGatewayClient(
        base_url="http://equity-core-rust:8080",
        api_key="test-secret-key",
        transport=transport,
    )

    res_tok = await client.tokenize("sess-1", "NIK 3174011205880001", "trace-abc")
    assert res_tok["http_status"] == 200
    assert res_tok["data"]["tokenized_text"] == "NIK <PII_NIK_01>"

    res_pol = await client.policies_lookup("sess-1", "trace-abc")
    assert res_pol["http_status"] == 403
    assert res_pol["data"]["status"] == "VERIFICATION_REQUIRED"

    await client.kyc_verify("sess-1", "trace-abc", nik="<PII_NIK_01>", phone_number="<PII_PHONE_01>")
    await client.claims_lookup("sess-1", "trace-abc", policy_number="POL-EQ-2026-0001")
    await client.customer_360("sess-1", "trace-abc")
    await client.detokenize("sess-1", "Halo <PII_NIK_01>", "trace-abc")

    assert len(captured) == 6
    for req in captured:
        assert req["api_key"] == "test-secret-key"
        assert req["trace_id"] == "trace-abc"
