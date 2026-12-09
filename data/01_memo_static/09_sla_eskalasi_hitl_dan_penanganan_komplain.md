---
doc_code: MEMO-SLA-HITL-09
title: Standar SLA Contact Center, Matriks Eskalasi HITL, & Penanganan Komplain
version: "3.0"
effective_from: "2026-01-01"
layer: MEMO_STATIC
---

# Standar SLA, Eskalasi HITL, & Penanganan Komplain — PT Equity Life Indonesia

## 1. Aturan Keputusan AI Contact Center (HITL Confidence Gate)
Sistem AI SocioCrawlerMiner vNext wajib mematuhi ambang batas keputusan berikut:
1. **AUTO_SENT (Confidence ≥ 0.90 & Low Risk):** Pertanyaan informasional umum (FAQ, daftar RS rekanan, syarat dokumen, cara bayar VA) dengan sitasi dokumen resmi terverifikasi.
2. **DRAFT_FOR_AGENT (Confidence 0.65 – 0.89 atau Medium Risk):** Penjelasan status klaim `UNDER_REVIEW`, perhitungan *pro-rata*, permintaan perubahan data mayor, atau nasabah menanyakan alasan *repricing* premi 2027. AI membuat draf jawaban + sitasi agar diverifikasi Agent sebelum dikirim.
3. **ESCALATED (Confidence < 0.65 atau High Risk):** Wajib eskalasi instan ke Agent L2/L3 untuk:
   - Klaim bernilai > **Rp 100.000.000** atau klaim meninggal/penyakit kritis.
   - Nasabah mengancam pengaduan ke **OJK / LAPS SJK / media sosial**.
   - Permintaan penutupan polis (*Surrender*) atau banding klaim `REJECTED`.
   - Indikasi *fraud* (manipulasi kuitansi, klaim ganda di beberapa asuransi tanpa *Coordination of Benefits*).

## 2. SLA Penanganan Pengaduan Nasabah (POJK No. 18/POJK.07/2018)
- **Pengaduan Lisan (Telepon/Live Chat):** Diselesaikan maksimal **5 hari kerja** sejak pengaduan dicatat.
- **Pengaduan Tertulis (Email/Surat/Portal):** Diselesaikan maksimal **10 hari kerja** (dapat diperpanjang maksimal 10 hari kerja tambahan untuk kasus kompleks dengan pemberitahuan tertulis).
- **Penyelesaian Sengketa Eksternal:** Apabila tidak tercapai kesepakatan, nasabah berhak mengajukan penyelesaian melalui **Lembaga Alternatif Penyelesaian Sengketa Sektor Jasa Keuangan (LAPS SJK)** atau jalur pengadilan.
