---
doc_code: RAG-RS-JKT-2026
title: Daftar Rumah Sakit Rekanan Cashless Jabodetabek (Tier 1 & VIP)
version: "2026.4"
effective_from: "2026-10-01"
effective_until: "2027-03-31"
layer: RAG_DYNAMIC
---

# Daftar 10 Rumah Sakit Rekanan Cashless Jabodetabek — PT Equity Life Indonesia

Seluruh rumah sakit di bawah ini mendukung penerbitan **Guarantee Letter (GL) Cashless 24/7** untuk polis kesehatan berstatus `ACTIVE` (`cashless_enabled = true`).

| No | Nama Rumah Sakit | Alamat Lengkap | Wilayah | Plan yang Diterima | Fasilitas Fast-Track GL (60 Menit) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **RS Pondok Indah – Pondok Indah** | Jl. Metro Duta Kav. UE, Pondok Indah, Kebayoran Lama, Jakarta Selatan 12310 | Jakarta Selatan | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 2 | **RS Medistra** | Jl. Jenderal Gatot Subroto Kav. 59, Setiabudi, Jakarta Selatan 12950 | Jakarta Selatan | `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 3 | **Siloam Hospitals Semanggi (MRCCC)** | Jl. Garnisun Dalam No. 2–3, Karet Semanggi, Jakarta Selatan 12930 | Jakarta Selatan | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 4 | **RS Abdi Waluyo** | Jl. HOS. Cokroaminoto No. 31–33, Menteng, Jakarta Pusat 10350 | Jakarta Pusat | `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 5 | **RS Pantai Indah Kapuk (RS PIK)** | Jl. Pantai Indah Utara 3, Kapuk Muara, Penjaringan, Jakarta Utara 14460 | Jakarta Utara | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 6 | **Mayapada Hospital Jakarta Selatan** | Jl. Lebak Bulus I Kav. 29, Cilandak, Jakarta Selatan 12440 | Jakarta Selatan | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 7 | **RS Pondok Indah – Puri Indah** | Jl. Puri Indah Raya Blok S-2, Kembangan Selatan, Jakarta Barat 11610 | Jakarta Barat | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 8 | **Eka Hospital BSD** | Central Business District Lot IX, BSD City, Tangerang Selatan 15321 | Tangerang | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Ya (`PRIORITY` & `CORPORATE`) |
| 9 | **RS Mitra Keluarga Bekasi Barat** | Jl. Jenderal Ahmad Yani, Kayuringin Jaya, Bekasi Selatan 17144 | Bekasi | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Standar (2 Jam) |
| 10 | **RS Hermina Depok** | Jl. Siliwangi No. 50, Pancoran Mas, Depok 16436 | Depok | `EQ-HEALTH-GOLD`, `EQ-HEALTH-PLAT`, `EQ-CORP-VIP` | Standar (2 Jam) |

## Catatan Operasional Penting
- **RS Medistra** dan **RS Abdi Waluyo** khusus menerima fasilitas Cashless untuk plan **`EQ-HEALTH-PLAT`** dan **`EQ-CORP-VIP`**. Pemegang polis `EQ-HEALTH-GOLD` yang dirawat di kedua RS tersebut tetap dapat mengajukan klaim melalui mekanisme **Reimbursement** sesuai plafon plan.
- Pasien dengan polis `GRACE_PERIOD` atau `LAPSED` akan ditolak otomatis pada mesin EDC Cashless dan wajib membayar deposit pribadi terlebih dahulu.
