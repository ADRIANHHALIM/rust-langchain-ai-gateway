---
doc_code: MEMO-SOP-UWCLM-04
title: SOP Underwriting, KYC, Grace Period, & Eskalasi Klaim
version: "3.1"
effective_from: "2026-01-01"
layer: MEMO_STATIC
---

# SOP Underwriting, KYC, & Penanganan Klaim — PT Equity Life Indonesia

## 1. Prosedur KYC (Know Your Customer) & Data Privacy
1. Setiap nasabah wajib memiliki status `kyc_status = VERIFIED` sebelum pencairan klaim di atas Rp 10.000.000 atau perubahan rekening penerima manfaat.
2. Dokumen KYC wajib: e-KTP asli (16 digit NIK), NPWP (untuk premi > Rp 100 juta/tahun), dan verifikasi kesesuaian nama rekening bank dengan nama Pemegang Polis.
3. Jika status KYC adalah `PENDING_DOC` atau `INCOMPLETE`, AI Contact Center **dilarang** menyetujui atau menjanjikan jadwal pencairan klaim dan wajib meminta nasabah melengkapi dokumen melalui portal resmi atau mengalihkan ke Agent HITL.
4. **Kebijakan PII Tokenization:** Sistem AI tidak diperbolehkan menyimpan atau menampilkan NIK, CIF, atau nomor rekening asli ke model LLM. Semua PII wajib ditokenisasi oleh `equity-core-rust` (contoh: `<PII_NIK_01>`).

## 2. Masa Leluasa (*Grace Period*) & Pemulihan Polis (*Reinstatement*)
- **Masa Leluasa (*Grace Period*):** **45 hari kalender** sejak tanggal jatuh tempo premi.
  - Selama `GRACE_PERIOD`, perlindungan jiwa tetap berlaku (bila terjadi klaim meninggal, premi tertunggak akan dipotong dari UP), namun **fasilitas Cashless Kesehatan dibekukan sementara** hingga premi lunas.
- **Polis Lewat Waktu (`LAPSED`):** Terjadi setelah melewati 45 hari grace period tanpa pembayaran (dan nilai tunai tidak mencukupi untuk *Automatic Premium Loan*).
  - Selama `LAPSED`, seluruh manfaat pertanggungan **tidak berlaku** dan klaim yang timbul pada masa lapsed otomatis berstatus `REJECTED`.
- **Pemulihan Polis (*Reinstatement*):** Dapat diajukan maksimal **24 bulan** sejak tanggal lapsed dengan melunasi seluruh premi tertunggak beserta bunga (jika ada) dan mengisi Pernyataan Kesehatan terbaru (tunduk pada persetujuan Underwriting).

## 3. Dokumen Wajib Pengajuan Klaim
### A. Klaim Kesehatan (Reimbursement)
1. Formulir Klaim Kesehatan yang diisi lengkap & ditandatangani Pemegang Polis.
2. Kuitansi asli bermeterai + rincian biaya rumah sakit (*itemized billing*).
3. Resume Medis asli yang ditandatangani dokter spesialis penanggung jawab.
4. Salinan hasil pemeriksaan penunjang (laboratorium, radiologi, patologi anatomi).

### B. Klaim Meninggal Dunia (*Death Benefit*)
1. Formulir Klaim Meninggal Dunia & Surat Keterangan Kematian dari RS/Kelurahan (Akta Kematian Dukcapil).
2. Polis Asli (atau Surat Keterangan Kehilangan dari Kepolisian jika hilang).
3. Berita Acara Kepolisian (wajib jika meninggal akibat kecelakaan).
4. Identitas (KTP) Tertanggung dan seluruh Penerima Manfaat yang tercantum di polis.

## 4. Matriks SLA & Alur Eskalasi Human-in-the-Loop (HITL)
| Jenis Layanan | SLA Standar | SLA Priority / Corporate | Kondisi Wajib Eskalasi ke Agent HITL |
| :--- | :--- | :--- | :--- |
| Penerbitan Guarantee Letter (GL) Awal | 2 Jam | 60 Menit | Polis `GRACE_PERIOD`/`LAPSED`, atau indikasi *pre-existing* |
| Evaluasi Klaim Reimbursement | 14 Hari Kerja | 7 Hari Kerja | Nilai klaim > Rp 100.000.000 atau dokumen medis tidak sinkron |
| Klaim Penyakit Kritis / Meninggal | 14 Hari Kerja | 10 Hari Kerja | **Seluruh** klaim meninggal & penyakit kritis wajib review manusia |
| Sengketa / Banding Klaim `REJECTED` | 5 Hari Kerja | 3 Hari Kerja | **Wajib** eskalasi ke Senior Claims Analyst (AI dilarang memutus) |
