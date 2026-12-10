import json
import os
from pathlib import Path
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.hybrid_retriever import HybridRetriever
from app.orchestrator import TriMemoryOrchestrator
from app.rag_ingestion import ingest_dynamic_rag

app = FastAPI(
    title="SocioCrawlerMiner vNext — Equity AI Engine",
    version="0.2.0",
    description="Tri-Memory AI Brain (Static MeMo, Dynamic Hybrid RAG + Reranker, Zero-Trust Exact SQL)",
)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://equity_admin:equity_secure_pass_2026@postgres:5432/equity_ai",
)
RUST_CORE_URL = os.getenv("RUST_CORE_URL", "http://equity-core-rust:8080")
SOCIOCRAWLER_BASE_URL = os.getenv("SOCIOCRAWLER_BASE_URL", "http://10.10.10.41:3000")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://10.10.10.42:11434")
OLLAMA_LLM_MODEL = os.getenv("OLLAMA_LLM_MODEL", "qwen2.5:14b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")
DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))

_retriever = HybridRetriever(database_url=DATABASE_URL)
_orchestrator = TriMemoryOrchestrator(retriever=_retriever)


class RagSearchRequest(BaseModel):
    query: str
    top_k: int = 4
    include_future: bool = False


class EquityRespondRequest(BaseModel):
    session_id: str
    message: str
    trace_id: str | None = None
    include_future: bool = False


@app.get("/health")
def health_check() -> dict[str, Any]:
    pg_status = "error"
    pgvector_status = "error"

    try:
        with psycopg.connect(DATABASE_URL, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                pg_status = "ok"
                cur.execute(
                    "SELECT extname FROM pg_extension WHERE extname = 'vector';"
                )
                row = cur.fetchone()
                if row and row[0] == "vector":
                    pgvector_status = "ok"
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "degraded",
                "service": "equity-ai-langchain",
                "postgres": pg_status,
                "pgvector": pgvector_status,
                "error": str(exc),
            },
        )

    return {
        "status": "ok" if pg_status == "ok" and pgvector_status == "ok" else "degraded",
        "service": "equity-ai-langchain",
        "phase": "phase-2-tri-memory",
        "postgres": pg_status,
        "pgvector": pgvector_status,
        "rust_core_url": RUST_CORE_URL,
        "sociocrawler_base_url": SOCIOCRAWLER_BASE_URL,
        "ollama_base_url": OLLAMA_BASE_URL,
        "models": {
            "llm": OLLAMA_LLM_MODEL,
            "embedding": OLLAMA_EMBED_MODEL,
            "reranker": os.getenv("RERANKER_MODEL", "ms-marco-MultiBERT-L-12"),
        },
    }


@app.get("/api/v1/rag/manifest")
def get_rag_manifest() -> dict[str, Any]:
    manifest_path = DATA_DIR / "02_rag_dynamic" / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="RAG manifest.json not found")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


@app.post("/api/v1/rag/ingest")
def rag_ingest_endpoint() -> dict[str, Any]:
    try:
        return ingest_dynamic_rag(database_url=DATABASE_URL, data_dir=DATA_DIR)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"RAG ingestion failed: {exc}")


@app.post("/api/v1/rag/search")
async def rag_search_endpoint(req: RagSearchRequest) -> dict[str, Any]:
    try:
        results = await _retriever.search(
            query=req.query,
            top_k=req.top_k,
            include_future=req.include_future,
        )
        return {
            "status": "ok",
            "query": req.query,
            "include_future": req.include_future,
            "results_count": len(results),
            "results": results,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"RAG search failed: {exc}")


@app.post("/api/v1/equity/respond")
async def equity_respond_endpoint(req: EquityRespondRequest) -> dict[str, Any]:
    if not req.session_id.strip() or not req.message.strip():
        raise HTTPException(
            status_code=400,
            detail="session_id and message must not be empty",
        )
    try:
        return await _orchestrator.respond(
            session_id=req.session_id,
            message=req.message,
            trace_id=req.trace_id,
            include_future=req.include_future,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Orchestrator failed: {exc}")
