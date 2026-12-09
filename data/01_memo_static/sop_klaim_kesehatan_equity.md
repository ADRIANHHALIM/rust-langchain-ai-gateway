---
doc_code: SOP-CLM-HLT-2026-01
title: SOP Klaim Kesehatan Equity (Cashless & Reimbursement)
version: "2.4"
effective_date: "2026-01-01"
layer: MEMO_STATIC
---

# SOP Klaim Kesehatan — Equity Edition (v2.4)

## 1. Ketentuan Umum & Prinsip Zero-Halusinasi
1. Setiap informasi status polis dan klaim **wajib** diverifikasi melalui sistem Exact SQL (`equity_policies` & `equity_claims`).
2. AI Contact Center **dilarang** menebak nominal manfaat, masa tunggu, atau persetujuan klaim tanpa sitasi dokumen resmi (`SOP-CLM-HLT-2026-01`).
3. Nasabah dengan polis berstatus `GRACE_PERIOD` atau `LAPSED` tidak dapat menggunakan fasilitas **Cashless** secara otomatis dan wajib dieskalasi ke Agent HITL.

## 2. Prosedur Klaim Cashless (Rawat Inap)
- **Syarat Utama:** Polis berstatus `ACTIVE`, fitur `cashless_enabled = true`, dan rumah sakit termasuk dalam jaringan rekanan resmi Equity.
- **Dokumen Wajib di RS Rekanan:**
  1. Kartu Peserta Digital / Fisik Equity.
  2. Identitas resmi (KTP/Paspor) — *Catatan sistem: NIK wajib ditokenisasi di PII Vault sebelum diproses AI*.
  3. Surat Pengantar Rawat Inap dari dokter.
- **SLA Penerbitan Guarantee Letter (GL):** Maksimal **2 jam** sejak dokumen medis awal diterima lengkap oleh tim Case Monitoring.

## 3. Prosedur Klaim Reimbursement
- **Batas Pengajuan:** Maksimal **30 hari kalender** sejak tanggal keluar rumah sakit (discharge).
- **Dokumen Wajib:**
  1. Formulir Klaim Kesehatan yang ditandatangani Pemegang Polis.
  2. Kuitansi asli bermeterai beserta rincian biaya (itemized billing).
  3. Resume medis asli yang ditandatangani dokter penanggung jawab.
  4. Hasil pemeriksaan penunjang (lab, radiologi, dll.).
- **SLA Pembayaran:** Maksimal **14 hari kerja** setelah dokumen dinyatakan lengkap (*clean claim*).

## 4. Aturan Eskalasi Human-in-the-Loop (HITL)
Wajib alihkan ke Agent manusia (mode *Draft* / *Escalate*) apabila:
- Nilai klaim melebihi **Rp 100.000.000**.
- Terindikasi kondisi *pre-existing* atau masa tunggu (< 12 bulan sejak polis aktif).
- Nasabah mengajukan keberatan/sengketa atas keputusan klaim `REJECTED`.
