"""MeMo Static Memory loader & topic-based selector for data/01_memo_static/."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path


TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "profil": (
        "profil",
        "sejarah",
        "visi",
        "misi",
        "kantor",
        "alamat",
        "rbc",
        "aaji",
        "kontak",
        "call center",
        "1500",
    ),
    "produk_jiwa": (
        "jiwa",
        "meninggal",
        "uang pertanggungan",
        "unit link",
        "paydi",
        "rider",
        "critical illness",
        "penyakit kritis",
        "term",
        "cuti premi",
        "maturity",
        "eq-life",
        "eq-term",
    ),
    "produk_kesehatan": (
        "kesehatan",
        "rawat inap",
        "plafon",
        "kamar",
        "icu",
        "waiting period",
        "masa tunggu",
        "cashless",
        "reimbursement",
        "pro-rata",
        "penyakit khusus",
        "pre-existing",
        "eq-health",
    ),
    "sop_klaim": (
        "sop",
        "underwriting",
        "kyc",
        "grace period",
        "masa leluasa",
        "lapsed",
        "reinstatement",
        "pemulihan",
        "dokumen klaim",
        "reimbursement",
        "guarantee letter",
        "sla",
        "eskalasi",
        "klaim",
    ),
    "faq": (
        "faq",
        "cara bayar",
        "virtual account",
        "autodebet",
        "frekuensi",
        "ubah data",
        "beneficiary",
        "penerima manfaat",
        "kartu hilang",
        "e-card",
        "surrender",
        "tutup polis",
    ),
    "kepatuhan": (
        "ojk",
        "uu pdp",
        "pdp",
        "privasi",
        "pii",
        "free-look",
        "aml",
        "apu-ppt",
        "pihak ketiga",
        "regulasi",
    ),
    "korporasi": (
        "korporasi",
        "corporate",
        "employee benefit",
        "kumpulan",
        "group",
        "ekspatriat",
        "loss ratio",
        "eq-corp",
    ),
    "investasi": (
        "investasi",
        "subdana",
        "fund",
        "switching",
        "top-up",
        "withdrawal",
        "nab",
        "nav",
    ),
    "hitl": (
        "komplain",
        "pengaduan",
        "laps",
        "sengketa",
        "banding",
        "fraud",
        "hitl",
    ),
    "syariah": (
        "syariah",
        "takaful",
        "tabarru",
        "wakalah",
        "wakaf",
        "surplus",
        "haji",
        "umrah",
        "dps",
    ),
}

FILENAME_TOPIC_MAP: dict[str, list[str]] = {
    "01_profil_equity.md": ["profil"],
    "02_produk_asuransi_jiwa.md": ["produk_jiwa"],
    "03_produk_asuransi_kesehatan.md": ["produk_kesehatan"],
    "04_sop_underwriting_dan_klaim.md": ["sop_klaim", "produk_kesehatan"],
    "05_faq_layanan_nasabah.md": ["faq"],
    "06_regulasi_ojk_dan_uu_pdp.md": ["kepatuhan"],
    "07_produk_employee_benefit_corporate.md": ["korporasi", "produk_kesehatan"],
    "08_panduan_investasi_subdana_paydi.md": ["investasi", "produk_jiwa"],
    "09_sla_eskalasi_hitl_dan_penanganan_komplain.md": ["hitl", "sop_klaim"],
    "10_produk_asuransi_syariah_takaful.md": ["syariah"],
    "sop_klaim_kesehatan_equity.md": ["sop_klaim", "produk_kesehatan"],
}


@dataclass(frozen=True)
class MemoDoc:
    doc_code: str
    title: str
    version: str
    filename: str
    topics: list[str]
    content: str
    search_blob: str = field(repr=False)


def _parse_frontmatter(raw: str, filename: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    body = raw
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, flags=re.DOTALL)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip('"').strip("'")
        body = m.group(2).strip()
    meta.setdefault("doc_code", Path(filename).stem.upper())
    meta.setdefault("title", Path(filename).stem.replace("_", " ").title())
    meta.setdefault("version", "1.0")
    return meta, body


class MemoStaticLoader:
    """Loads and topic-indexes static Markdown knowledge from data/01_memo_static/."""

    def __init__(self, memo_dir: str | Path | None = None) -> None:
        base_data = Path(os.getenv("DATA_DIR", "/app/data"))
        self.memo_dir = Path(memo_dir) if memo_dir else (base_data / "01_memo_static")
        self.docs: list[MemoDoc] = []
        self.by_topic: dict[str, list[MemoDoc]] = {}
        self.reload()

    def reload(self) -> None:
        self.docs = []
        self.by_topic = {topic: [] for topic in TOPIC_KEYWORDS}
        if not self.memo_dir.exists():
            return

        for md_path in sorted(self.memo_dir.glob("*.md")):
            raw = md_path.read_text(encoding="utf-8")
            meta, body = _parse_frontmatter(raw, md_path.name)
            topics = list(FILENAME_TOPIC_MAP.get(md_path.name, []))
            if not topics:
                lower_all = f"{meta['title']} {body}".lower()
                for topic, kws in TOPIC_KEYWORDS.items():
                    if any(kw in lower_all for kw in kws):
                        topics.append(topic)
                if not topics:
                    topics = ["profil"]

            doc = MemoDoc(
                doc_code=meta["doc_code"],
                title=meta["title"],
                version=meta["version"],
                filename=md_path.name,
                topics=topics,
                content=body,
                search_blob=f"{meta['doc_code']} {meta['title']} {body}".lower(),
            )
            self.docs.append(doc)
            for t in topics:
                self.by_topic.setdefault(t, []).append(doc)

    def infer_topics(self, query: str) -> list[str]:
        q = query.lower()
        scored: list[tuple[int, str]] = []
        for topic, kws in TOPIC_KEYWORDS.items():
            hits = sum(1 for kw in kws if kw in q)
            if hits > 0:
                scored.append((hits, topic))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [t for _, t in scored]

    def select_relevant(
        self,
        query: str,
        topics: list[str] | None = None,
        max_docs: int = 3,
    ) -> list[MemoDoc]:
        if not self.docs:
            return []

        active_topics = set(topics or []) | set(self.infer_topics(query))
        query_terms = [w for w in re.findall(r"[a-z0-9\-]+", query.lower()) if len(w) >= 3]

        scored: list[tuple[float, MemoDoc]] = []
        for doc in self.docs:
            score = 0.0
            topic_overlap = len(active_topics.intersection(doc.topics))
            score += topic_overlap * 5.0
            for term in query_terms:
                if term in doc.search_blob:
                    score += 1.0
            if score > 0:
                scored.append((score, doc))

        scored.sort(key=lambda x: x[0], reverse=True)
        if not scored:
            return self.docs[:max_docs]
        return [d for _, d in scored[:max_docs]]

    @staticmethod
    def format_context(docs: list[MemoDoc]) -> str:
        blocks = []
        for d in docs:
            blocks.append(
                f"=== DOKUMEN STATIS [{d.doc_code}, Hal. 1] — {d.title} (v{d.version}) ===\n"
                f"{d.content}"
            )
        return "\n\n".join(blocks)
