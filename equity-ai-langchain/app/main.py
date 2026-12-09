import json
import os
from pathlib import Path
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException

app = FastAPI(
    title="SocioCrawlerMiner vNext — Equity AI Engine",
    version="0.1.0",
    description="Tri-Memory AI Brain (Static MeMo, Dynamic Hybrid RAG, Exact SQL Tooling)",
)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://equity_admin:equity_secure_pass_2026@postgres:5432/equity_ai",
)
RUST_CORE_URL = os.getenv("RUST_CORE_URL", "http://equity-core-rust:8080")
SOCIOCRAWLER_BASE_URL = os.getenv("SOCIOCRAWLER_BASE_URL", "http://10.10.10.41:3000")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://10.10.10.42:11434")
OLLAMA_LLM_MODEL = os.getenv("OLLAMA_LLM_MODEL", "gemma2:27b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))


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
        "phase": "phase-0-scaffolding",
        "postgres": pg_status,
        "pgvector": pgvector_status,
        "rust_core_url": RUST_CORE_URL,
        "sociocrawler_base_url": SOCIOCRAWLER_BASE_URL,
        "ollama_base_url": OLLAMA_BASE_URL,
        "models": {
            "llm": OLLAMA_LLM_MODEL,
            "embedding": OLLAMA_EMBED_MODEL,
        },
    }


@app.get("/api/v1/rag/manifest")
def get_rag_manifest() -> dict[str, Any]:
    manifest_path = DATA_DIR / "02_rag_dynamic" / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="RAG manifest.json not found")
    return json.loads(manifest_path.read_text(encoding="utf-8"))
