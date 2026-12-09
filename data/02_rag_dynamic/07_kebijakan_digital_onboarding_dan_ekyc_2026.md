---
doc_code: RAG-EKYC-ONBOARD-2026
title: Kebijakan Digital Onboarding, e-KYC Dukcapil, & Non-Medical Limit 2026
version: "1.4"
effective_from: "2026-06-01"
effective_until: "2027-06-01"
layer: RAG_DYNAMIC
---

# Kebijakan Digital Onboarding, e-KYC, & Non-Medical Limit — 2026

## 1. Alur Verifikasi e-KYC Mandiri
Bagi nasabah dengan status `kyc_status = PENDING_DOC` atau `INCOMPLETE`, pemutakhiran KYC dapat diselesaikan dalam **< 10 menit** melalui aplikasi Equity Care Mobile:
1. Foto e-KTP asli (sistem melakukan OCR otomatis & pencocokan ke gateway Dukcapil).
2. *Liveness Detection* (swafoto biometrik 3D anti-spoofing).
3. Unggah buku tabungan / *e-Statement* halaman pertama yang menampilkan nama pemilik rekening sesuai KTP.
4. Khusus ekspatriat / WNA: Wajib mengunggah **Paspor aktif + KITAS/KITAP** yang masih berlaku minimal 6 bulan.

## 2. Batas Uang Pertanggungan Non-Medis (*Non-Medical Limit* / NML)
| Kelompok Usia Masuk | Batas UP Tanpa Pemeriksaan Medis (NML) | Wajib Video Call Verification (SEOJK PAYDI) |
| :--- | :--- | :--- |
| 1 – 40 Tahun | Hingga **Rp 2.500.000.000** | Ya (khusus produk `EQ-LIFE-UNIT`) |
| 41 – 50 Tahun | Hingga **Rp 1.500.000.000** | Ya (khusus produk `EQ-LIFE-UNIT`) |
| 51 – 60 Tahun | Hingga **Rp 750.000.000** | Wajib untuk semua produk Jiwa & Kesehatan |
| > 60 Tahun | Wajib *Full Medical Check-Up* (MCU Panel C) | Wajib |
