"""Zero-Trust async HTTP client for equity-core-rust Security Gateway.

All PII tokenization/detokenization, KYC verification, and Exact SQL operations
MUST flow through this client with X-Internal-API-Key and X-Trace-Id headers.
"""

from __future__ import annotations

import os
from typing import Any

import httpx


class RustGatewayClient:
    """Async Zero-Trust client to equity-core-rust (never logs raw PII or keys)."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = (
            base_url or os.getenv("RUST_CORE_URL", "http://equity-core-rust:8080")
        ).rstrip("/")
        self.api_key = (
            api_key
            or os.getenv("INTERNAL_API_KEY")
            or os.getenv("EQUITY_INTERNAL_API_KEY")
            or ""
        )
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _headers(self, trace_id: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-Internal-API-Key": self.api_key,
            "X-Trace-Id": trace_id,
        }

    async def _post(
        self,
        path: str,
        payload: dict[str, Any],
        trace_id: str,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self._transport,
        ) as client:
            resp = await client.post(url, json=payload, headers=self._headers(trace_id))
            try:
                body = resp.json()
            except Exception:
                body = {"status": "INVALID_JSON", "message": resp.text[:200]}
            return {
                "http_status": resp.status_code,
                "trace_id": resp.headers.get("x-trace-id", trace_id),
                "data": body,
            }

    async def tokenize(
        self,
        session_id: str,
        text: str,
        trace_id: str,
    ) -> dict[str, Any]:
        return await self._post(
            "/api/v1/pii/tokenize",
            {"session_id": session_id, "text": text},
            trace_id,
        )

    async def detokenize(
        self,
        session_id: str,
        text: str,
        trace_id: str,
    ) -> dict[str, Any]:
        return await self._post(
            "/api/v1/pii/detokenize",
            {"session_id": session_id, "text": text},
            trace_id,
        )

    async def kyc_verify(
        self,
        session_id: str,
        trace_id: str,
        nik: str | None = None,
        cif_number: str | None = None,
        phone_number: str | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"session_id": session_id}
        if nik:
            payload["nik"] = nik
        if cif_number:
            payload["cif_number"] = cif_number
        if phone_number:
            payload["phone_number"] = phone_number
        if email:
            payload["email"] = email
        return await self._post("/api/v1/equity/kyc/verify", payload, trace_id)

    async def policies_lookup(
        self,
        session_id: str,
        trace_id: str,
        policy_number: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"session_id": session_id}
        if policy_number:
            payload["policy_number"] = policy_number
        return await self._post("/api/v1/equity/policies/lookup", payload, trace_id)

    async def claims_lookup(
        self,
        session_id: str,
        trace_id: str,
        policy_number: str | None = None,
        claim_number: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"session_id": session_id}
        if policy_number:
            payload["policy_number"] = policy_number
        if claim_number:
            payload["claim_number"] = claim_number
        return await self._post("/api/v1/equity/claims/lookup", payload, trace_id)

    async def customer_360(
        self,
        session_id: str,
        trace_id: str,
    ) -> dict[str, Any]:
        return await self._post(
            "/api/v1/equity/customer-360",
            {"session_id": session_id},
            trace_id,
        )
