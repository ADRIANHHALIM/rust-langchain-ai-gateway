"""2-Stage Deterministic LangChain LCEL Tri-Memory Orchestrator.

Zero-Trust architecture:
- NEVER queries equity_customers / equity_policies / equity_claims directly.
- NEVER logs raw PII or stores raw PII in Redis chat history or semantic cache.
- Stage 1: Structured JSON Intent Router (temp=0.0)
- Stage 2: Parallel Fetch -> Grounded Synthesis (temp=0.1) -> Verifier -> Detokenize
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from typing import Any

import redis.asyncio as aioredis
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_ollama import ChatOllama

from app.hybrid_retriever import HybridRetriever
from app.memo_memory import MemoStaticLoader
from app.rag_ingestion import embed_text_async
from app.rust_client import RustGatewayClient
from app.semantic_cache import RedisSemanticCache, is_cacheable
from app.verifier import verify_response

logger = logging.getLogger("equity_ai_orchestrator")

CLAIM_NO_RE = re.compile(r"\bCLM-[A-Z]{2,6}-\d{4}-\d{3,6}\b")
PII_TOKEN_EXTRACT_RE = re.compile(r"<PII_([A-Z]+)_\d{2,}>")

ROUTER_SYSTEM_PROMPT = """Anda adalah Intent Router untuk AI Contact Center PT Equity Life Indonesia.
Tugas Anda HANYA mengembalikan objek JSON valid (tanpa teks tambahan, tanpa markdown fence) dengan schema:
{
  "layers": ["MEMO_STATIC" | "HYBRID_RAG" | "EXACT_SQL"],
  "memo_topics": ["profil" | "produk_jiwa" | "produk_kesehatan" | "sop_klaim" | "faq" | "kepatuhan" | "korporasi" | "investasi" | "hitl" | "syariah"],
  "need_kyc_verify": true atau false,
  "need_policies": true atau false,
  "need_claims": true atau false,
  "search_query": "kata kunci pencarian singkat dalam Bahasa Indonesia"
}

Panduan routing:
- MEMO_STATIC: profil perusahaan, detail produk jiwa/kesehatan/syariah/unit link, waiting period, grace period, SOP klaim/reimbursement, FAQ umum, regulasi OJK/UU PDP.
- HYBRID_RAG: daftar rumah sakit rekanan cashless, promo autodebet/cashless Q4 2026, NAB/NAV subdana, kurs valas, evakuasi medis, surat edaran penyesuaian premi.
- EXACT_SQL: pertanyaan tentang polis pribadi, status polis/klaim nasabah, nominal UP/premi/klaim milik nasabah, atau pesan yang berisi token identitas (<PII_NIK_01>, <PII_CIF_01>, <PII_POLICY_01>, <PII_PHONE_01>).
- Jika pesan berisi token identitas untuk verifikasi (misal <PII_NIK_01> dan <PII_PHONE_01>), set need_kyc_verify=true, need_policies=true, need_claims=true, dan masukkan "EXACT_SQL" ke layers."""

SYNTHESIS_SYSTEM_PROMPT = """Anda adalah Equity Care AI, asisten layanan nasabah resmi PT Equity Life Indonesia.
Gunakan Bahasa Indonesia yang formal, sopan, jelas, dan ringkas.

ATURAN WAJIB ZERO-HALUSINASI:
1. Jawab HANYA berdasarkan KONTEKS RESMI yang diberikan di bawah ini. Jangan mengarang kebijakan, syarat, atau angka apa pun.
2. SITASI WAJIB: Setiap fakta yang diambil dari DOKUMEN STATIS atau DOKUMEN DINAMIS WAJIB menyertakan sitasi persis seperti label pada header dokumen, yaitu format [DOC_CODE, Hal. X] (contoh: [RAG-PROMO-AD-Q4-2026, Hal. 1] atau [MEMO-PROD-HLT-03, Hal. 1]).
3. ANGKA EKSAK: Jika terdapat data EXACT SQL (polis/klaim nasabah), tampilkan seluruh angka nominal Rupiah (UP, premi tahunan, nominal klaim, nominal disetujui) PERSIS SAMA dengan data JSON (gunakan format Rp 5.000.000.000, Rp 42.500.000, dst). DILARANG mengubah, menebak, atau mengarang angka baru.
4. Jika terdapat risk_flags atau hitl_escalation_required pada data klaim, sampaikan dengan sopan bahwa klaim sedang memerlukan peninjauan tim Senior Claims / Agent kami.
5. Jangan pernah menyebut dokumen atau kebijakan tahun 2027 jika tidak ada dalam konteks yang diberikan."""


class TriMemoryOrchestrator:
    """2-Stage Deterministic LCEL Orchestrator for SocioCrawlerMiner vNext."""

    def __init__(
        self,
        rust_client: RustGatewayClient | None = None,
        memo_loader: MemoStaticLoader | None = None,
        retriever: HybridRetriever | None = None,
        semantic_cache: RedisSemanticCache | None = None,
        redis_url: str | None = None,
    ) -> None:
        self.rust = rust_client or RustGatewayClient()
        self.memo = memo_loader or MemoStaticLoader()
        self.retriever = retriever or HybridRetriever()
        self.cache = semantic_cache or RedisSemanticCache()
        self.redis_url = redis_url or os.getenv("REDIS_URL", "redis://redis:6379")
        self._redis: Any | None = None

        ollama_url = os.getenv("OLLAMA_BASE_URL", "http://10.10.10.42:11434")
        llm_model = os.getenv("OLLAMA_LLM_MODEL", "qwen2.5:14b")

        self.router_timeout = float(os.getenv("ROUTER_TIMEOUT_SECS", "10.0"))
        self.synth_timeout = float(os.getenv("SYNTH_TIMEOUT_SECS", "25.0"))

        self.router_llm = ChatOllama(
            model=llm_model,
            base_url=ollama_url,
            temperature=0.0,
            format="json",
            num_predict=120,
            client_kwargs={"timeout": self.router_timeout},
        )
        self.synth_llm = ChatOllama(
            model=llm_model,
            base_url=ollama_url,
            temperature=0.1,
            num_predict=350,
            client_kwargs={"timeout": self.synth_timeout},
        )

        self.router_chain = (
            ChatPromptTemplate.from_messages(
                [
                    ("system", ROUTER_SYSTEM_PROMPT),
                    ("human", "Riwayat singkat:\n{history}\n\nPesan nasabah (ter-tokenisasi):\n{message}"),
                ]
            )
            | self.router_llm
            | StrOutputParser()
        )

        self.synth_chain = (
            ChatPromptTemplate.from_messages(
                [
                    ("system", SYNTHESIS_SYSTEM_PROMPT),
                    (
                        "human",
                        "Riwayat percakapan (ter-tokenisasi):\n{history}\n\n"
                        "KONTEKS RESMI:\n{context}\n\n"
                        "Pesan nasabah:\n{message}",
                    ),
                ]
            )
            | self.synth_llm
            | StrOutputParser()
        )

    def _get_redis(self) -> Any:
        if self._redis is None:
            self._redis = aioredis.from_url(self.redis_url, decode_responses=True)
        return self._redis

    async def _load_chat_history(self, session_id: str, limit: int = 6) -> list[dict[str, str]]:
        try:
            r = self._get_redis()
            raw_items = await r.lrange(f"chat:history:{session_id}", -limit, -1)
            return [json.loads(x) for x in raw_items]
        except Exception:
            return []

    async def _append_chat_history(
        self,
        session_id: str,
        tokenized_user_msg: str,
        tokenized_ai_reply: str,
    ) -> None:
        try:
            r = self._get_redis()
            key = f"chat:history:{session_id}"
            await r.rpush(
                key,
                json.dumps({"role": "user", "content": tokenized_user_msg}, ensure_ascii=False),
                json.dumps({"role": "assistant", "content": tokenized_ai_reply}, ensure_ascii=False),
            )
            await r.ltrim(key, -12, -1)
            await r.expire(key, 1800)
        except Exception:
            pass

    @staticmethod
    def _fmt_idr(amount: int) -> str:
        return f"Rp {amount:,}".replace(",", ".")

    @classmethod
    def _build_deterministic_grounded_reply(
        cls,
        memo_docs: list[Any],
        rag_chunks: list[dict[str, Any]],
        exact_sql_data: dict[str, Any],
        hitl_escalation_required: bool,
    ) -> str:
        """Deterministic grounded synthesis fallback if Ollama LLM times out (Zero-Halusinasi)."""
        sections: list[str] = []

        if exact_sql_data:
            policies = exact_sql_data.get("policies") or []
            claims = exact_sql_data.get("claims") or []
            if policies:
                lines = ["Berikut ringkasan polis aktif/terdaftar Anda berdasarkan data sistem resmi:"]
                for p in policies:
                    lines.append(
                        f"- **{p['policy_number']}** ({p['product_name']} / `{p['product_code']}`): "
                        f"Status **{p['policy_status']}**, Uang Pertanggungan **{cls._fmt_idr(int(p['sum_assured']))}**, "
                        f"Premi Tahunan **{cls._fmt_idr(int(p['annual_premium']))}**, "
                        f"Cashless: {'Aktif' if p['cashless_enabled'] else 'Tidak Aktif'}."
                    )
                sections.append("\n".join(lines))
            if claims:
                lines = ["Berikut status klaim terdaftar Anda:"]
                for c in claims:
                    lines.append(
                        f"- **{c['claim_number']}** (Polis {c['policy_number']}, {c['claim_type']} — {c.get('hospital_name') or '-'}): "
                        f"Status **{c['claim_status']}**, Nominal Pengajuan **{cls._fmt_idr(int(c['claim_amount']))}**, "
                        f"Nominal Disetujui **{cls._fmt_idr(int(c['approved_amount']))}**. "
                        f"Catatan: {c.get('notes') or '-'}"
                    )
                if hitl_escalation_required:
                    lines.append(
                        "Catatan Eskalasi: Klaim ini memiliki indikator risiko/HITL sehingga memerlukan peninjauan tim Senior Claims & Agent kami."
                    )
                sections.append("\n".join(lines))

        if rag_chunks:
            lines = ["Berdasarkan dokumen resmi terbaru PT Equity Life Indonesia:"]
            for ch in rag_chunks[:3]:
                snippet = " ".join(ch["content"].splitlines()[:5]).strip()
                lines.append(f"- {snippet[:380]} {ch['citation_label']}")
            sections.append("\n".join(lines))

        if memo_docs and not exact_sql_data:
            lines = ["Berdasarkan ketentuan resmi PT Equity Life Indonesia:"]
            for d in memo_docs[:2]:
                snippet = " ".join(
                    ln.strip() for ln in d.content.splitlines() if ln.strip() and not ln.startswith("#")
                )[:420]
                lines.append(f"- **{d.title}**: {snippet} [{d.doc_code}, Hal. 1]")
            sections.append("\n".join(lines))

        if not sections:
            return (
                "Terima kasih telah menghubungi PT Equity Life Indonesia. "
                "Mohon maaf, informasi spesifik yang Anda cari belum tersedia pada basis pengetahuan saat ini."
            )
        return "\n\n".join(sections)

    @staticmethod
    def _format_history(items: list[dict[str, str]]) -> str:
        if not items:
            return "(Belum ada riwayat)"
        return "\n".join(f"{it['role'].upper()}: {it['content'][:300]}" for it in items[-6:])

    @staticmethod
    def _extract_tokens_by_kind(tokenized_text: str) -> dict[str, list[str]]:
        by_kind: dict[str, list[str]] = {}
        for m in PII_TOKEN_EXTRACT_RE.finditer(tokenized_text):
            kind = m.group(1)
            tok = m.group(0)
            by_kind.setdefault(kind, [])
            if tok not in by_kind[kind]:
                by_kind[kind].append(tok)
        return by_kind

    def _apply_deterministic_routing_rules(
        self,
        route: dict[str, Any],
        tokenized_text: str,
        tokens_by_kind: dict[str, list[str]],
        history: list[dict[str, str]],
    ) -> dict[str, Any]:
        layers = {str(x).upper() for x in (route.get("layers") or [])}
        lower = tokenized_text.lower()

        has_primary_id = bool(tokens_by_kind.get("NIK") or tokens_by_kind.get("CIF"))
        has_secondary_id = bool(
            tokens_by_kind.get("PHONE")
            or tokens_by_kind.get("EMAIL")
            or (tokens_by_kind.get("NIK") and tokens_by_kind.get("CIF"))
        )

        # Deterministic KYC trigger when 2+ identity tokens appear
        if has_primary_id and has_secondary_id:
            route["need_kyc_verify"] = True
            route["need_policies"] = True
            route["need_claims"] = True
            layers.add("EXACT_SQL")

        # Deterministic Exact SQL trigger on personal policy/claim queries
        if (
            tokens_by_kind.get("POLICY")
            or CLAIM_NO_RE.search(tokenized_text)
            or any(
                kw in lower
                for kw in (
                    "polis saya",
                    "klaim saya",
                    "status polis",
                    "status klaim",
                    "cek polis",
                    "cek klaim",
                    "nominal klaim",
                    "uang pertanggungan saya",
                )
            )
        ):
            layers.add("EXACT_SQL")
            if "klaim" in lower or CLAIM_NO_RE.search(tokenized_text):
                route["need_claims"] = True
            if "polis" in lower or tokens_by_kind.get("POLICY") or not route.get("need_claims"):
                route["need_policies"] = True

        # Deterministic Hybrid RAG trigger for dynamic promos/hospitals/NAV/repricing
        if any(
            kw in lower
            for kw in (
                "promo",
                "autodebet",
                "cashback",
                "rs rekanan",
                "rumah sakit",
                "jabodetabek",
                "singapura",
                "malaysia",
                "nab",
                "nav",
                "kurs",
                "evakuasi",
                "air ambulance",
                "repricing",
                "penyesuaian premi",
                "2027",
            )
        ):
            layers.add("HYBRID_RAG")

        # Deterministic MeMo Static trigger for static SOP/FAQ/product queries
        if any(
            kw in lower
            for kw in (
                "waiting period",
                "masa tunggu",
                "grace period",
                "masa leluasa",
                "reimbursement",
                "sop",
                "profil",
                "produk",
                "syariah",
                "takaful",
                "unit link",
                "paydi",
                "cara bayar",
                "surrender",
            )
        ):
            layers.add("MEMO_STATIC")

        # If previous turn asked for KYC and user now sends identity tokens, ensure policies & claims
        if history and has_primary_id and any("verifikasi" in h.get("content", "").lower() for h in history[-2:]):
            route["need_kyc_verify"] = True
            route["need_policies"] = True
            route["need_claims"] = True
            layers.add("EXACT_SQL")

        if not layers:
            layers.add("MEMO_STATIC")

        route["layers"] = sorted(layers)
        route.setdefault("memo_topics", [])
        route.setdefault("search_query", tokenized_text)
        return route

    async def respond(
        self,
        session_id: str,
        message: str,
        trace_id: str | None = None,
        include_future: bool = False,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        tid = trace_id or str(uuid.uuid4())

        # ------------------------------------------------------------------
        # 1. Tokenize inbound message via Rust Security Gateway (Zero-Trust)
        # ------------------------------------------------------------------
        tok_res = await self.rust.tokenize(session_id=session_id, text=message, trace_id=tid)
        if tok_res["http_status"] != 200:
            raise RuntimeError(f"Rust PII tokenize failed: status={tok_res['http_status']}")
        tokenized_msg: str = tok_res["data"]["tokenized_text"]
        tokens_by_kind = self._extract_tokens_by_kind(tokenized_msg)

        # ------------------------------------------------------------------
        # 2. Check Redis Semantic Cache (L1 Exact <15ms -> L2 Cosine >= 0.96)
        # ------------------------------------------------------------------
        query_embedding: list[float] | None = None
        if not include_future and is_cacheable(tokenized_msg):
            cached = await self.cache.lookup_exact(tokenized_msg)
            if cached is None:
                query_embedding = await embed_text_async(tokenized_msg)
                cached = await self.cache.lookup(tokenized_msg, query_embedding)
            if cached is not None:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                logger.info(
                    "respond cache_hit=true trace_id=%s session_id=%s latency_ms=%d",
                    tid,
                    session_id,
                    latency_ms,
                )
                return {
                    "trace_id": tid,
                    "session_id": session_id,
                    "routing_layers": cached["routing_layers"],
                    "delivery_mode": cached["delivery_mode"],
                    "confidence_score": cached["confidence_score"],
                    "citations": cached["citations"],
                    "risk_flags": cached.get("risk_flags", []),
                    "verifier_passed": cached["verifier_passed"],
                    "cache_hit": True,
                    "reply": cached["reply"],
                    "tokenized_reply": cached["tokenized_reply"],
                    "latency_ms": latency_ms,
                }

        # ------------------------------------------------------------------
        # 3. Stage 1: Structured JSON Intent Router (temp=0.0)
        # ------------------------------------------------------------------
        history = await self._load_chat_history(session_id)
        history_str = self._format_history(history)

        try:
            raw_route = await asyncio.wait_for(
                self.router_chain.ainvoke(
                    {"history": history_str, "message": tokenized_msg}
                ),
                timeout=self.router_timeout,
            )
            route = json.loads(raw_route)
            if not isinstance(route, dict):
                route = {}
        except Exception as exc:
            logger.warning("router_llm fallback to deterministic rules trace_id=%s err=%s", tid, type(exc).__name__)
            route = {}

        route = self._apply_deterministic_routing_rules(
            route=route,
            tokenized_text=tokenized_msg,
            tokens_by_kind=tokens_by_kind,
            history=history,
        )
        layers: list[str] = route["layers"]

        # ------------------------------------------------------------------
        # 4. KYC Verification (if identity tokens present) + Parallel Fetch
        # ------------------------------------------------------------------
        kyc_locked = False
        kyc_failed_msg: str | None = None
        verification_required = False
        upstream_risk_flags: list[str] = []
        hitl_escalation_required = False

        if route.get("need_kyc_verify"):
            kyc_res = await self.rust.kyc_verify(
                session_id=session_id,
                trace_id=tid,
                nik=(tokens_by_kind.get("NIK") or [None])[0],
                cif_number=(tokens_by_kind.get("CIF") or [None])[0],
                phone_number=(tokens_by_kind.get("PHONE") or [None])[0],
                email=(tokens_by_kind.get("EMAIL") or [None])[0],
            )
            k_status = kyc_res["http_status"]
            k_data = kyc_res["data"]
            if k_status == 423 or k_data.get("status") == "KYC_LOCKED":
                kyc_locked = True
                upstream_risk_flags.append("KYC_LOCKED")
            elif k_status != 200:
                kyc_failed_msg = k_data.get(
                    "message",
                    "Verifikasi identitas gagal. Mohon periksa kembali NIK dan nomor HP terdaftar Anda.",
                )

        # Short-circuit on KYC_LOCKED
        if kyc_locked:
            locked_reply = (
                "Mohon maaf, sesi verifikasi KYC Anda sementara dikunci setelah 3 kali percobaan gagal "
                "demi keamanan data nasabah. Percakapan ini akan segera kami eskalasikan kepada Agent "
                "Layanan Nasabah PT Equity Life Indonesia [MEMO-SOP-UWCLM-04, Hal. 1]."
            )
            ver = verify_response(
                reply_text=locked_reply,
                routing_layers=["KYC"],
                memo_doc_codes=["MEMO-SOP-UWCLM-04"],
                upstream_risk_flags=["KYC_LOCKED"],
                kyc_locked=True,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "trace_id": tid,
                "session_id": session_id,
                "routing_layers": ["KYC"],
                "delivery_mode": ver.delivery_mode,
                "confidence_score": ver.confidence_score,
                "citations": ver.citations,
                "risk_flags": ver.risk_flags,
                "verifier_passed": ver.verifier_passed,
                "cache_hit": False,
                "reply": locked_reply,
                "tokenized_reply": locked_reply,
                "latency_ms": latency_ms,
            }

        # Short-circuit on KYC failure (when user specifically attempted KYC)
        if kyc_failed_msg is not None:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "trace_id": tid,
                "session_id": session_id,
                "routing_layers": ["KYC"],
                "delivery_mode": "auto_reply",
                "confidence_score": 0.95,
                "citations": [],
                "risk_flags": [],
                "verifier_passed": True,
                "cache_hit": False,
                "reply": kyc_failed_msg,
                "tokenized_reply": kyc_failed_msg,
                "latency_ms": latency_ms,
            }

        # Parallel execution across Tri-Memory layers
        async def _noop() -> Any:
            return None

        rag_task = (
            self.retriever.search(
                query=route.get("search_query") or tokenized_msg,
                top_k=4,
                include_future=include_future,
                query_embedding=query_embedding,
            )
            if "HYBRID_RAG" in layers
            else _noop()
        )

        pol_token = (tokens_by_kind.get("POLICY") or [None])[0]
        clm_match = CLAIM_NO_RE.search(tokenized_msg)
        clm_no = clm_match.group(0) if clm_match else None

        pol_task = (
            self.rust.policies_lookup(session_id=session_id, trace_id=tid, policy_number=pol_token)
            if ("EXACT_SQL" in layers and route.get("need_policies", True))
            else _noop()
        )
        clm_task = (
            self.rust.claims_lookup(
                session_id=session_id,
                trace_id=tid,
                policy_number=pol_token,
                claim_number=clm_no,
            )
            if ("EXACT_SQL" in layers and route.get("need_claims", True))
            else _noop()
        )
        c360_task = (
            self.rust.customer_360(session_id=session_id, trace_id=tid)
            if "EXACT_SQL" in layers
            else _noop()
        )

        rag_chunks, pol_res, clm_res, c360_res = await asyncio.gather(
            rag_task, pol_task, clm_task, c360_task
        )

        memo_docs = (
            self.memo.select_relevant(
                query=tokenized_msg,
                topics=route.get("memo_topics") or None,
                max_docs=2,
            )
            if "MEMO_STATIC" in layers
            else []
        )

        # Evaluate Exact SQL responses (VERIFICATION_REQUIRED / IDOR_BLOCKED / Risk Flags)
        exact_sql_data: dict[str, Any] = {}
        idor_blocked = False

        for res in (pol_res, clm_res):
            if not res:
                continue
            status_code = res["http_status"]
            data = res["data"]
            if status_code == 403 and data.get("status") == "VERIFICATION_REQUIRED":
                verification_required = True
            elif status_code == 403 and data.get("code") == "IDOR_BLOCKED":
                idor_blocked = True
                upstream_risk_flags.append("IDOR_BLOCKED")
            elif status_code == 200:
                if "policies" in data:
                    exact_sql_data["policies"] = data["policies"]
                if "claims" in data:
                    exact_sql_data["claims"] = data["claims"]
                    for cl in data["claims"]:
                        if cl.get("hitl_escalation_required"):
                            hitl_escalation_required = True
                        for rf in cl.get("risk_flags") or []:
                            if rf not in upstream_risk_flags:
                                upstream_risk_flags.append(rf)

        if c360_res and c360_res["http_status"] == 200 and c360_res["data"].get("kyc_verified"):
            exact_sql_data["customer_360"] = c360_res["data"].get("summary")

        # Short-circuit on IDOR_BLOCKED
        if idor_blocked:
            idor_reply = (
                "Mohon maaf, akses ditolak karena nomor polis atau klaim yang Anda minta tidak terdaftar "
                "pada profil CIF terverifikasi Anda. Demi keamanan data, permintaan ini dicatat untuk "
                "peninjauan tim keamanan kami."
            )
            ver = verify_response(
                reply_text=idor_reply,
                routing_layers=["EXACT_SQL"],
                upstream_risk_flags=upstream_risk_flags,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "trace_id": tid,
                "session_id": session_id,
                "routing_layers": ["EXACT_SQL"],
                "delivery_mode": ver.delivery_mode,
                "confidence_score": ver.confidence_score,
                "citations": ver.citations,
                "risk_flags": ver.risk_flags,
                "verifier_passed": ver.verifier_passed,
                "cache_hit": False,
                "reply": idor_reply,
                "tokenized_reply": idor_reply,
                "latency_ms": latency_ms,
            }

        # Short-circuit on VERIFICATION_REQUIRED (zero data/numbers leaked!)
        if verification_required and not exact_sql_data:
            ver_req_reply = (
                "Untuk melindungi kerahasiaan data polis dan klaim Anda, silakan lakukan verifikasi "
                "identitas (KYC) terlebih dahulu dengan mengirimkan 2 data terdaftar Anda, misalnya "
                "**NIK (16 digit)** dan **Nomor HP** atau **Email** yang terdaftar di PT Equity Life Indonesia "
                "[MEMO-SOP-UWCLM-04, Hal. 1]."
            )
            ver = verify_response(
                reply_text=ver_req_reply,
                routing_layers=["EXACT_SQL"],
                memo_doc_codes=["MEMO-SOP-UWCLM-04"],
                verification_required=True,
            )
            await self._append_chat_history(session_id, tokenized_msg, ver_req_reply)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "trace_id": tid,
                "session_id": session_id,
                "routing_layers": ["EXACT_SQL"],
                "delivery_mode": "auto_reply",
                "confidence_score": ver.confidence_score,
                "citations": ver.citations,
                "risk_flags": ["VERIFICATION_REQUIRED"],
                "verifier_passed": ver.verifier_passed,
                "cache_hit": False,
                "reply": ver_req_reply,
                "tokenized_reply": ver_req_reply,
                "latency_ms": latency_ms,
            }

        # ------------------------------------------------------------------
        # 5. Stage 2: Grounded Synthesis (LCEL temp=0.1, strict citations)
        # ------------------------------------------------------------------
        context_parts: list[str] = []
        if memo_docs:
            memo_ctx = "\n\n".join(
                f"=== DOKUMEN STATIS [{d.doc_code}, Hal. 1] — {d.title} ===\n{d.content[:1800]}"
                for d in memo_docs
            )
            context_parts.append(memo_ctx)
        if rag_chunks:
            context_parts.append(self.retriever.format_context(rag_chunks))
        if exact_sql_data:
            context_parts.append(
                "=== DATA EXACT SQL NASABAH (Sumber: exact_sql:equity_policies & exact_sql:equity_claims) ===\n"
                + json.dumps(exact_sql_data, ensure_ascii=False, indent=2)
            )

        context_str = "\n\n".join(context_parts) if context_parts else "Tidak ada dokumen relevan ditemukan."
        try:
            tokenized_reply = await asyncio.wait_for(
                self.synth_chain.ainvoke(
                    {
                        "history": history_str,
                        "context": context_str,
                        "message": tokenized_msg,
                    }
                ),
                timeout=self.synth_timeout,
            )
            tokenized_reply = tokenized_reply.strip()
        except Exception as exc:
            logger.warning("synth_llm timeout/fallback trace_id=%s err=%s", tid, type(exc).__name__)
            tokenized_reply = self._build_deterministic_grounded_reply(
                memo_docs=memo_docs,
                rag_chunks=rag_chunks or [],
                exact_sql_data=exact_sql_data,
                hitl_escalation_required=hitl_escalation_required,
            )

        # ------------------------------------------------------------------
        # 6. Post-Generation Grounding Verifier & Delivery Mode Gate
        # ------------------------------------------------------------------
        ver = verify_response(
            reply_text=tokenized_reply,
            routing_layers=layers,
            rag_chunks=rag_chunks or [],
            memo_doc_codes=[d.doc_code for d in memo_docs],
            exact_sql_data=exact_sql_data or None,
            upstream_risk_flags=upstream_risk_flags,
            hitl_escalation_required=hitl_escalation_required,
            kyc_locked=kyc_locked,
            verification_required=verification_required,
        )

        # ------------------------------------------------------------------
        # 7. Save Tokenized History, Store Semantic Cache (non-PII), Detokenize
        # ------------------------------------------------------------------
        await self._append_chat_history(session_id, tokenized_msg, tokenized_reply)

        final_reply = tokenized_reply
        if "<PII_" in tokenized_reply:
            detok_res = await self.rust.detokenize(
                session_id=session_id, text=tokenized_reply, trace_id=tid
            )
            if detok_res["http_status"] == 200:
                final_reply = detok_res["data"].get("detokenized_text", tokenized_reply)

        if (
            not include_future
            and ver.verifier_passed
            and ver.delivery_mode == "auto_reply"
            and is_cacheable(tokenized_msg, routing_layers=layers, reply_text=tokenized_reply)
        ):
            if query_embedding is None:
                query_embedding = await embed_text_async(tokenized_msg)
            await self.cache.store(
                tokenized_text=tokenized_msg,
                query_embedding=query_embedding,
                routing_layers=layers,
                payload={
                    "routing_layers": layers,
                    "delivery_mode": ver.delivery_mode,
                    "confidence_score": ver.confidence_score,
                    "citations": ver.citations,
                    "risk_flags": ver.risk_flags,
                    "verifier_passed": ver.verifier_passed,
                    "reply": final_reply,
                    "tokenized_reply": tokenized_reply,
                },
            )

        latency_ms = int((time.perf_counter() - t0) * 1000)
        logger.info(
            "respond cache_hit=false trace_id=%s session_id=%s layers=%s delivery_mode=%s verifier=%s latency_ms=%d",
            tid,
            session_id,
            ",".join(layers),
            ver.delivery_mode,
            ver.verifier_passed,
            latency_ms,
        )

        return {
            "trace_id": tid,
            "session_id": session_id,
            "routing_layers": layers,
            "delivery_mode": ver.delivery_mode,
            "confidence_score": ver.confidence_score,
            "citations": ver.citations,
            "risk_flags": ver.risk_flags,
            "verifier_passed": ver.verifier_passed,
            "cache_hit": False,
            "reply": final_reply,
            "tokenized_reply": tokenized_reply,
            "latency_ms": latency_ms,
        }
