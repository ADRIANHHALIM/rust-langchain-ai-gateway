"""Idempotent Dynamic RAG ingestion pipeline (Manifest -> Chunking -> Ollama Embed -> pgvector)."""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

import httpx
import psycopg

EMBED_DIM = 1024


def _normalize_dim(vec: list[float], target_dim: int = EMBED_DIM) -> list[float]:
    """Ensure vector matches pgvector(1024) column dimension while preserving cosine geometry."""
    if len(vec) < target_dim:
        vec = vec + [0.0] * (target_dim - len(vec))
    elif len(vec) > target_dim:
        vec = vec[:target_dim]
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def embed_text_sync(text: str) -> list[float]:
    """Generate normalized 1024-dim embedding via Ollama (supports bge-m3 & nomic-embed-text)."""
    base_url = os.getenv("OLLAMA_BASE_URL", "http://10.10.10.42:11434").rstrip("/")
    model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")

    with httpx.Client(timeout=60.0) as client:
        # Prefer modern /api/embed endpoint
        resp = client.post(
            f"{base_url}/api/embed",
            json={"model": model, "input": text},
        )
        if resp.status_code == 200:
            data = resp.json()
            embeddings = data.get("embeddings")
            if embeddings and isinstance(embeddings, list) and embeddings[0]:
                return _normalize_dim(embeddings[0])

        # Fallback to legacy /api/embeddings
        resp2 = client.post(
            f"{base_url}/api/embeddings",
            json={"model": model, "prompt": text},
        )
        resp2.raise_for_status()
        emb = resp2.json().get("embedding")
        if not emb:
            raise RuntimeError(f"Ollama returned empty embedding for model={model}")
        return _normalize_dim(emb)


async def embed_text_async(text: str) -> list[float]:
    """Async variant for query-time embedding."""
    base_url = os.getenv("OLLAMA_BASE_URL", "http://10.10.10.42:11434").rstrip("/")
    model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{base_url}/api/embed",
            json={"model": model, "input": text},
        )
        if resp.status_code == 200:
            data = resp.json()
            embeddings = data.get("embeddings")
            if embeddings and isinstance(embeddings, list) and embeddings[0]:
                return _normalize_dim(embeddings[0])

        resp2 = await client.post(
            f"{base_url}/api/embeddings",
            json={"model": model, "prompt": text},
        )
        resp2.raise_for_status()
        emb = resp2.json().get("embedding")
        if not emb:
            raise RuntimeError(f"Ollama returned empty embedding for model={model}")
        return _normalize_dim(emb)


def _strip_frontmatter(raw: str) -> str:
    m = re.match(r"^---\s*\n.*?\n---\s*\n(.*)$", raw, flags=re.DOTALL)
    return m.group(1).strip() if m else raw.strip()


def domain_adaptive_chunk(
    markdown_text: str,
    target_chars: int = 700,
    overlap_chars: int = 120,
) -> list[dict[str, str]]:
    """Chunk Markdown preserving headings, clauses, and table rows (~700 chars, ~120 overlap)."""
    body = _strip_frontmatter(markdown_text)
    lines = body.splitlines()

    # Group lines into sections by Markdown headings
    sections: list[tuple[str, list[str]]] = []
    current_heading = "Ringkasan"
    current_lines: list[str] = []

    for line in lines:
        if re.match(r"^#{1,3}\s+", line):
            if current_lines:
                sections.append((current_heading, current_lines))
                current_lines = []
            current_heading = re.sub(r"^#{1,3}\s+", "", line).strip()
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_heading, current_lines))

    chunks: list[dict[str, str]] = []
    for heading, sec_lines in sections:
        # Keep non-empty lines/table rows intact
        clean_lines = [ln for ln in sec_lines if ln.strip()]
        if not clean_lines:
            continue

        buf: list[str] = []
        buf_len = 0
        header_prefix = f"## {heading}\n"

        for ln in clean_lines:
            if buf and (buf_len + len(ln) + 1) > target_chars:
                chunk_text = header_prefix + "\n".join(buf)
                chunks.append({"section_title": heading, "content": chunk_text.strip()})
                # Build ~overlap_chars tail from previous lines
                tail: list[str] = []
                tail_len = 0
                for prev in reversed(buf):
                    if tail_len + len(prev) > overlap_chars and tail:
                        break
                    tail.insert(0, prev)
                    tail_len += len(prev) + 1
                buf = tail + [ln]
                buf_len = sum(len(x) + 1 for x in buf)
            else:
                buf.append(ln)
                buf_len += len(ln) + 1

        if buf:
            chunk_text = header_prefix + "\n".join(buf)
            chunks.append({"section_title": heading, "content": chunk_text.strip()})

    return chunks


def _vec_to_pg(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def ingest_dynamic_rag(
    database_url: str | None = None,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Idempotently ingest all documents listed in data/02_rag_dynamic/manifest.json."""
    db_url = database_url or os.getenv(
        "DATABASE_URL",
        "postgresql://equity_admin:equity_secure_pass_2026@postgres:5432/equity_ai",
    )
    base_dir = Path(data_dir) if data_dir else Path(os.getenv("DATA_DIR", "/app/data"))
    rag_dir = base_dir / "02_rag_dynamic"
    manifest_path = rag_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    docs_ingested = 0
    chunks_upserted = 0
    details: list[dict[str, Any]] = []

    with psycopg.connect(db_url, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            for item in manifest.get("documents", []):
                doc_code = item["doc_code"]
                title = item["title"]
                filename = item["file"]
                category = item.get("category", "RAG_DYNAMIC")
                version = str(item.get("version", "1.0"))
                eff_from = item.get("effective_from")
                eff_until = item.get("effective_until")
                is_active = bool(item.get("is_active", True))
                doc_meta = {
                    "region": item.get("region", "NATIONAL"),
                    "tags": item.get("tags", []),
                    "version": version,
                    "effective_from": eff_from,
                    "effective_until": eff_until,
                }

                file_path = rag_dir / filename
                if not file_path.exists():
                    continue
                raw_md = file_path.read_text(encoding="utf-8")
                chunks = domain_adaptive_chunk(raw_md)

                # Upsert document registry row idempotently
                cur.execute(
                    """
                    INSERT INTO rag_documents (
                        doc_code, title, category, source_path, version,
                        effective_date, expiry_date, is_active, metadata, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, NOW())
                    ON CONFLICT (doc_code) DO UPDATE SET
                        title = EXCLUDED.title,
                        category = EXCLUDED.category,
                        source_path = EXCLUDED.source_path,
                        version = EXCLUDED.version,
                        effective_date = EXCLUDED.effective_date,
                        expiry_date = EXCLUDED.expiry_date,
                        is_active = EXCLUDED.is_active,
                        metadata = EXCLUDED.metadata,
                        updated_at = NOW()
                    RETURNING id
                    """,
                    (
                        doc_code,
                        title,
                        category,
                        f"data/02_rag_dynamic/{filename}",
                        version,
                        eff_from,
                        eff_until,
                        is_active,
                        json.dumps(doc_meta),
                    ),
                )
                doc_id = cur.fetchone()[0]

                # Upsert chunks idempotently on (document_id, chunk_index)
                for idx, ch in enumerate(chunks):
                    citation_label = f"[{doc_code}, Hal. {idx + 1}]"
                    emb = embed_text_sync(f"{title}\n{ch['content']}")
                    ch_meta = {
                        "doc_code": doc_code,
                        "version": version,
                        "page": idx + 1,
                        "effective_from": eff_from,
                        "effective_until": eff_until,
                        "region": item.get("region", "NATIONAL"),
                        "tags": item.get("tags", []),
                    }
                    cur.execute(
                        """
                        INSERT INTO rag_chunks (
                            document_id, chunk_index, section_title, content,
                            citation_label, embedding, metadata
                        )
                        VALUES (%s, %s, %s, %s, %s, %s::vector, %s::jsonb)
                        ON CONFLICT (document_id, chunk_index) DO UPDATE SET
                            section_title = EXCLUDED.section_title,
                            content = EXCLUDED.content,
                            citation_label = EXCLUDED.citation_label,
                            embedding = EXCLUDED.embedding,
                            metadata = EXCLUDED.metadata
                        """,
                        (
                            doc_id,
                            idx,
                            ch["section_title"],
                            ch["content"],
                            citation_label,
                            _vec_to_pg(emb),
                            json.dumps(ch_meta),
                        ),
                    )
                    chunks_upserted += 1

                # Remove any stale trailing chunks if doc shrank in a newer version
                cur.execute(
                    "DELETE FROM rag_chunks WHERE document_id = %s AND chunk_index >= %s",
                    (doc_id, len(chunks)),
                )

                docs_ingested += 1
                details.append(
                    {
                        "doc_code": doc_code,
                        "version": version,
                        "effective_from": eff_from,
                        "effective_until": eff_until,
                        "chunks": len(chunks),
                    }
                )

            cur.execute("SELECT COUNT(*) FROM rag_chunks")
            total_chunks_in_db = int(cur.fetchone()[0])
        conn.commit()

    return {
        "status": "ok",
        "documents_processed": docs_ingested,
        "chunks_upserted": chunks_upserted,
        "total_chunks_in_db": total_chunks_in_db,
        "embedding_model": os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest"),
        "details": details,
    }
