"""Redis Semantic Cache (cosine similarity >= 0.96, TTL 3600s) for non-PII informational queries."""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

import numpy as np
import redis.asyncio as aioredis

PII_TOKEN_RE = re.compile(r"<PII_[A-Z]+_\d{2,}>")
PERSONAL_QUERY_HINTS = (
    "polis saya",
    "klaim saya",
    "status polis",
    "status klaim",
    "cek polis",
    "cek klaim",
    "rekening saya",
    "verifikasi",
    "kyc",
    "nik ",
    "cif ",
)
NON_CACHEABLE_LAYERS = {"EXACT_SQL", "KYC", "CUSTOMER_360"}


def is_cacheable(
    tokenized_text: str,
    routing_layers: list[str] | None = None,
    reply_text: str | None = None,
) -> bool:
    """Strictly bypass cache if any PII token, personal query, or Exact SQL / KYC layer is involved."""
    if PII_TOKEN_RE.search(tokenized_text):
        return False
    if reply_text and PII_TOKEN_RE.search(reply_text):
        return False
    if routing_layers and any(layer.upper() in NON_CACHEABLE_LAYERS for layer in routing_layers):
        return False
    lower = tokenized_text.lower()
    if any(hint in lower for hint in PERSONAL_QUERY_HINTS):
        return False
    return True


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    if a.shape != b.shape or a.size == 0:
        return 0.0
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


class RedisSemanticCache:
    """Embedding-based semantic cache stored in Redis (non-PII general FAQ/RAG only)."""

    def __init__(
        self,
        redis_url: str | None = None,
        similarity_threshold: float = 0.96,
        ttl_seconds: int = 3600,
        redis_client: Any | None = None,
    ) -> None:
        self.redis_url = redis_url or os.getenv("REDIS_URL", "redis://redis:6379")
        self.similarity_threshold = similarity_threshold
        self.ttl_seconds = ttl_seconds
        self._client = redis_client
        self.key_prefix = "semcache:entry:"

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = aioredis.from_url(self.redis_url, decode_responses=True)
        return self._client

    async def lookup_exact(self, tokenized_text: str) -> dict[str, Any] | None:
        """L1 O(1) exact normalized-text Redis lookup (< 15 ms, zero Ollama round-trip)."""
        if not is_cacheable(tokenized_text):
            return None
        key_hash = hashlib.sha256(tokenized_text.strip().lower().encode("utf-8")).hexdigest()[:24]
        client = self._get_client()
        raw = await client.get(f"{self.key_prefix}{key_hash}")
        if not raw:
            return None
        try:
            entry = json.loads(raw)
            payload = entry.get("payload")
            if payload is not None:
                result = dict(payload)
                result["cache_similarity"] = 1.0
                return result
        except Exception:
            return None
        return None

    async def lookup(
        self,
        tokenized_text: str,
        query_embedding: list[float],
    ) -> dict[str, Any] | None:
        if not is_cacheable(tokenized_text):
            return None

        client = self._get_client()
        best_sim = -1.0
        best_payload: dict[str, Any] | None = None

        keys = await client.keys(f"{self.key_prefix}*")
        for key in keys:
            raw = await client.get(key)
            if not raw:
                continue
            try:
                entry = json.loads(raw)
                emb = entry.get("embedding")
                if not emb:
                    continue
                sim = cosine_similarity(query_embedding, emb)
                if sim >= self.similarity_threshold and sim > best_sim:
                    best_sim = sim
                    best_payload = entry.get("payload")
            except Exception:
                continue

        if best_payload is not None:
            result = dict(best_payload)
            result["cache_similarity"] = round(best_sim, 4)
            return result
        return None

    async def store(
        self,
        tokenized_text: str,
        query_embedding: list[float],
        routing_layers: list[str],
        payload: dict[str, Any],
    ) -> bool:
        reply_text = str(payload.get("tokenized_reply") or payload.get("reply") or "")
        if not is_cacheable(tokenized_text, routing_layers=routing_layers, reply_text=reply_text):
            return False

        key_hash = hashlib.sha256(tokenized_text.strip().lower().encode("utf-8")).hexdigest()[:24]
        key = f"{self.key_prefix}{key_hash}"
        entry = {
            "embedding": query_embedding,
            "payload": payload,
        }
        client = self._get_client()
        await client.setex(key, self.ttl_seconds, json.dumps(entry, ensure_ascii=False))
        return True
