---
doc_code: MEMO-COMP-OJK-06
title: Kepatuhan Regulasi OJK, UU PDP, & APU-PPT (AML/CFT)
version: "2.0"
effective_from: "2026-01-01"
layer: MEMO_STATIC
---

# Kepatuhan Regulasi OJK, UU PDP, & APU-PPT — PT Equity Life Indonesia

## 1. Pelindungan Data Pribadi (UU PDP No. 27 Tahun 2022)
- **Data Residency:** Seluruh data pribadi nasabah (PII: NIK, CIF, nomor rekening, riwayat medis, dan rekaman percakapan) wajib diproses dan disimpan 100% di infrastruktur **on-premise Indonesia** (`LXC 9001` & `LXC 9010`).
- **PII Tokenization Mandate:** Model AI (LLM/Embedding) **dilarang keras** menerima atau memproses PII mentah. `equity-core-rust` wajib menukar PII menjadi token sementara berbasis Redis (`<PII_NIK_01>`, `<PII_CIF_01>`) sebelum meneruskan prompt ke `equity-ai-langchain`.
- **Hak Subjek Data:** Nasabah berhak meminta salinan data pribadi, koreksi data, atau penarikan persetujuan pemasaran (dengan pengecualian kewajiban retensi catatan keuangan minimum 10 tahun sesuai regulasi OJK).

## 2. Kepatuhan POJK Perlindungan Konsumen & SEOJK PAYDI
- **Transparansi Produk:** Setiap penawaran atau penjelasan produk *Unit Link* (`EQ-LIFE-UNIT`) wajib memuat penjelasan biaya akuisisi, biaya asuransi (COI), dan pernyataan risiko fluktuasi pasar.
- **Masa Mempelajari Polis (*Free-Look Period*):** Nasabah memiliki hak membatalkan polis dalam **14 hari kalender** sejak polis diterima, dengan pengembalian premi penuh (dikurangi biaya pemeriksaan medis/administrasi jika ada; untuk PAYDI disesuaikan nilai unit berjalan).
- **Larangan Janji Imbal Hasil:** AI Contact Center maupun tenaga pemasar **dilarang** menjanjikan persentase keuntungan pasti atas subdana investasi.

## 3. Anti Pencucian Uang & Pencegahan Pendanaan Terorisme (APU-PPT / AML-CFT)
- **Enhanced Due Diligence (EDD):** Wajib dilakukan untuk nasabah berkategori *Politically Exposed Person* (PEP), warga negara asing (ekspatriat), atau transaksi premi tunggal / *top-up* ≥ **Rp 500.000.000** (atau ekuivalen USD 35.000).
- **Pembayaran Pihak Ketiga:** Pencairan klaim atau nilai tunai hanya boleh ditransfer ke rekening atas nama **Pemegang Polis** atau **Penerima Manfaat sah** yang tercantum di polis. Permintaan transfer ke rekening pihak ketiga wajib ditolak dan dieskalasi ke tim *Compliance & Fraud*.
