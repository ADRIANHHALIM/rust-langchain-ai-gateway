---
doc_code: MEMO-PROD-HLT-03
title: Katalog Produk Asuransi Kesehatan PT Equity Life Indonesia
version: "2.8"
effective_from: "2026-01-01"
layer: MEMO_STATIC
---

# Katalog Produk Asuransi Kesehatan — PT Equity Life Indonesia

## 1. Perbandingan Plan Kesehatan Utama

| Fitur / Manfaat | Equity Health Care Gold (`EQ-HEALTH-GOLD`) | Equity Health Care Platinum (`EQ-HEALTH-PLAT`) | Equity Corporate Group Health VIP (`EQ-CORP-VIP`) |
| :--- | :--- | :--- | :--- |
| **Wilayah Pertanggungan** | Indonesia & Malaysia | Asia (termasuk Singapura & Jepang) | Seluruh Dunia (kecuali AS) |
| **Batas Manfaat Tahunan** | Rp 1.000.000.000 | Rp 5.000.000.000 (Booster +Rp 2M) | Rp 10.000.000.000 |
| **Kelas Kamar Rawat Inap** | 1 Tempat Tidur (Standard Private) | 1 Tempat Tidur (VIP / Deluxe) | Suite / VVIP |
| **Biaya ICU / NICU / HCU** | Sesuai Tagihan (*As Charged*) | Sesuai Tagihan (*As Charged*) | Sesuai Tagihan (*As Charged*) |
| **Biaya Pembedahan & Anestesi** | Sesuai Tagihan | Sesuai Tagihan | Sesuai Tagihan |
| **Rawat Jalan Sebelum & Sesudah RI** | 30 hari sebelum & 60 hari sesudah | 30 hari sebelum & 90 hari sesudah | 60 hari sebelum & 90 hari sesudah |
| **Fasilitas Cashless** | Ya (RS Rekanan Indonesia) | Ya (RS Rekanan Asia) | Ya (Global Cashless Network) |

## 2. Masa Tunggu (*Waiting Period*)
- **Kecelakaan:** **0 hari** (berlaku langsung sejak polis aktif).
- **Penyakit Umum:** **30 hari kalender** sejak tanggal efektif polis atau tanggal pemulihan (*reinstatement*).
- **18 Penyakit Khusus** (batu empedu, batu ginjal, hernia, tumor jinak, katarak, amandel, hipertensi, diabetes melitus, TBC, dll.): **12 bulan (365 hari)** sejak polis aktif.
- **Kondisi yang Sudah Ada Sebelumnya (*Pre-Existing Conditions*):** Tidak ditanggung selama **24 bulan pertama** (atau sesuai *endorsement* khusus dari tim Underwriting).

## 3. Mekanisme Cashless vs Reimbursement
### A. Cashless (Non-Tunai di RS Rekanan)
- Berlaku **hanya** untuk polis berstatus `ACTIVE` dengan flag `cashless_enabled = true`.
- Nasabah cukup menunjukkan Kartu Peserta (fisik/e-Card) dan KTP di bagian admisi RS rekanan.
- Jika nasabah memilih kelas kamar lebih tinggi dari hak plan (di luar program promo resmi), selisih biaya kamar dan tindakan akan dihitung menggunakan mekanisme **Pro-Rata** dan menjadi tanggungan nasabah (*excess of claim*) yang dibayar langsung di kasir RS saat pulang.

### B. Reimbursement (Penggantian Biaya)
- Berlaku untuk perawatan di RS non-rekanan, rawat jalan pasca rawat inap, atau kondisi darurat ketika sistem cashless tidak dapat diproses.
- Wajib diajukan maksimal **30 hari kalender** sejak tanggal keluar RS (*discharge date*).
- Dana klaim yang disetujui akan ditransfer ke rekening bank atas nama Pemegang Polis dalam maksimal **14 hari kerja** sejak dokumen dinyatakan lengkap (*clean claim*).

## 4. Pengecualian Utama Asuransi Kesehatan
- Perawatan kosmetik/estetika, operasi plastik (kecuali rekonstruksi akibat kecelakaan), dan pengobatan kesuburan/bayi tabung.
- Pemeriksaan kesehatan rutin (*Medical Check-Up*) tanpa indikasi medis dan tanpa rujukan dokter.
- Perawatan gigi kecuali akibat kecelakaan yang merusak gigi asli alami.
- Perawatan akibat penyalahgunaan narkotika, alkohol, atau cedera yang disengaja.
