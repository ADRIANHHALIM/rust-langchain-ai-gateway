"""Hybrid RAG Retriever: pgvector HNSW + Indonesian FTS -> RRF (k=60) -> Temporal Filter -> FlashRank ONNX Reranker."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

import psycopg
from flashrank import Ranker, RerankRequest

from app.rag_ingestion import _vec_to_pg, embed_text_async

_RANKER_INSTANCE: Ranker | None = None

_ID_STOPWORDS = {
    "yang",
    "dan",
    "di",
    "ke",
    "dari",
    "untuk",
    "pada",
    "dengan",
    "atau",
    "apa",
    "bagaimana",
    "apakah",
    "saya",
    "kami",
    "bisa",
    "dapat",
    "ada",
    "ini",
    "itu",
    "jika",
    "kalau",
    "tolong",
    "jelaskan",
    "sebutkan",
    "tanya",
}


def get_reranker() -> Ranker:
    global _RANKER_INSTANCE
    if _RANKER_INSTANCE is None:
        model_name = os.getenv("RERANKER_MODEL", "ms-marco-MultiBERT-L-12")
        cache_dir = os.getenv("RERANKER_CACHE_DIR", "/app/.cache/flashrank")
        _RANKER_INSTANCE = Ranker(model_name=model_name, cache_dir=cache_dir)
    return _RANKER_INSTANCE


def _build_or_tsquery(query: str) -> str:
    tokens = [
        t
        for t in re.findall(r"[a-zA-Z0-9]+", query.lower())
        if len(t) >= 2 and t not in _ID_STOPWORDS
    ]
    if not tokens:
        tokens = re.findall(r"[a-zA-Z0-9]+", query.lower())
    return " | ".join(dict.fromkeys(tokens)) if tokens else ""


@dataclass
class RetrievedChunk:
    chunk_id: str
    doc_code: str
    title: str
    section_title: str
    citation_label: str
    content: str
    effective_date: str | None
    expiry_date: str | None
    rrf_score: float
    rerank_score: float


class HybridRetriever:
    """PostgreSQL Hybrid Search (pgvector + tsvector) + RRF(k=60) + FlashRank Reranker."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or os.getenv(
            "DATABASE_URL",
            "postgresql://equity_admin:equity_secure_pass_2026@postgres:5432/equity_ai",
        )

    async def search(
        self,
        query: str,
        top_k: int = 4,
        rrf_candidates: int = 15,
        include_future: bool = False,
        query_embedding: list[float] | None = None,
    ) -> list[dict[str, Any]]:
        emb = query_embedding if query_embedding is not None else await embed_text_async(query)
        pg_vec = _vec_to_pg(emb)
        ts_expr = _build_or_tsquery(query)

        temporal_clause = (
            "AND d.is_active = TRUE"
            if include_future
            else (
                "AND d.is_active = TRUE "
                "AND (d.effective_date IS NULL OR d.effective_date <= CURRENT_DATE) "
                "AND (d.expiry_date IS NULL OR d.expiry_date >= CURRENT_DATE)"
            )
        )

        dense_rows: list[tuple] = []
        sparse_rows: list[tuple] = []

        with psycopg.connect(self.database_url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                # 1. Dense Vector Search (pgvector HNSW cosine)
                cur.execute(
                    f"""
                    SELECT c.id::text, d.doc_code, d.title, COALESCE(c.section_title, ''),
                           c.citation_label, c.content,
                           d.effective_date::text, d.expiry_date::text,
                           (1.0 - (c.embedding <=> %s::vector)) AS dense_score
                    FROM rag_chunks c
                    JOIN rag_documents d ON c.document_id = d.id
                    WHERE c.embedding IS NOT NULL
                      {temporal_clause}
                    ORDER BY c.embedding <=> %s::vector ASC
                    LIMIT 20
                    """,
                    (pg_vec, pg_vec),
                )
                dense_rows = cur.fetchall()

                # 2. Sparse Lexical Search (Indonesian tsvector ts_rank_cd)
                if ts_expr:
                    cur.execute(
                        f"""
                        SELECT c.id::text, d.doc_code, d.title, COALESCE(c.section_title, ''),
                               c.citation_label, c.content,
                               d.effective_date::text, d.expiry_date::text,
                               ts_rank_cd(c.tsv, to_tsquery('indonesian', %s)) AS sparse_score
                        FROM rag_chunks c
                        JOIN rag_documents d ON c.document_id = d.id
                        WHERE c.tsv @@ to_tsquery('indonesian', %s)
                          {temporal_clause}
                        ORDER BY sparse_score DESC
                        LIMIT 20
                        """,
                        (ts_expr, ts_expr),
                    )
                    sparse_rows = cur.fetchall()

        # 3. Reciprocal Rank Fusion (RRF, k=60)
        k = 60.0
        merged: dict[str, dict[str, Any]] = {}

        for rank, row in enumerate(dense_rows, start=1):
            cid = row[0]
            merged[cid] = {
                "chunk_id": cid,
                "doc_code": row[1],
                "title": row[2],
                "section_title": row[3],
                "citation_label": row[4],
                "content": row[5],
                "effective_date": row[6],
                "expiry_date": row[7],
                "rrf_score": 1.0 / (k + rank),
                "dense_rank": rank,
                "sparse_rank": None,
            }

        for rank, row in enumerate(sparse_rows, start=1):
            cid = row[0]
            if cid in merged:
                merged[cid]["rrf_score"] += 1.0 / (k + rank)
                merged[cid]["sparse_rank"] = rank
            else:
                merged[cid] = {
                    "chunk_id": cid,
                    "doc_code": row[1],
                    "title": row[2],
                    "section_title": row[3],
                    "citation_label": row[4],
                    "content": row[5],
                    "effective_date": row[6],
                    "expiry_date": row[7],
                    "rrf_score": 1.0 / (k + rank),
                    "dense_rank": None,
                    "sparse_rank": rank,
                }

        if not merged:
            return []

        candidates = sorted(
            merged.values(),
            key=lambda x: x["rrf_score"],
            reverse=True,
        )[:rrf_candidates]

        # 4. Cross-Encoder Reranking (FlashRank ONNX CPU)
        passages = [
            {
                "id": c["chunk_id"],
                "text": f"{c['title']} — {c['section_title']}\n{c['content']}",
                "meta": c,
            }
            for c in candidates
        ]
        ranker = get_reranker()
        reranked = ranker.rerank(RerankRequest(query=query, passages=passages))

        results: list[dict[str, Any]] = []
        for item in reranked[:top_k]:
            meta = item["meta"]
            results.append(
                {
                    "chunk_id": meta["chunk_id"],
                    "doc_code": meta["doc_code"],
                    "title": meta["title"],
                    "section_title": meta["section_title"],
                    "citation_label": meta["citation_label"],
                    "content": meta["content"],
                    "effective_date": meta["effective_date"],
                    "expiry_date": meta["expiry_date"],
                    "rrf_score": round(float(meta["rrf_score"]), 6),
                    "rerank_score": round(float(item["score"]), 6),
                }
            )
        return results

    @staticmethod
    def format_context(chunks: list[dict[str, Any]]) -> str:
        blocks = []
        for ch in chunks:
            blocks.append(
                f"=== DOKUMEN DINAMIS {ch['citation_label']} — {ch['title']} "
                f"(Berlaku: {ch['effective_date']} s/d {ch['expiry_date']}) ===\n"
                f"{ch['content']}"
            )
        return "\n\n".join(blocks)
