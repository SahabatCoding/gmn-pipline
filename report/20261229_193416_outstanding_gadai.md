# Pengujian skema outstanding gadai · Issue #45

29 Desember 2026, mulai 19.34.16 WIB · PostgreSQL lokal 18.7 · Python 3.14.11 · pytest 9.2.0

**16 lulus, 0 gagal, 0 error, 0 dilewati** dalam 38,07 detik. Cakupan terdiri dari 14 kasus OSG dan 2 regresi SCH. Satu peringatan PytestCacheWarning terkait pembuatan direktori cache Windows (WinError 183). Kode keluar 0.

```powershell
.venv/Scripts/python.exe -m pytest -v -s --tb=short tests/load/test_outstanding_gadai.py tests/monitoring/test_schema.py
```

## Bukti sebelum pembersihan

OSG_003 membaca agregat dan seluruh baris dari database sementara sebelum fixture menutup sesi. Dua baris sintetis memiliki pokok 1.000.000,25 dan 2.500.000,50. Agregat memakai COUNT(*) dan SUM("pokokAwal") untuk UUID monitoring yang sama dan tanggal 30 Desember 2099.

| Pengukuran | Harapan | Staging | Induk setelah ATTACH | Selisih staging − induk |
| --- | ---: | ---: | ---: | ---: |
| COUNT | 2 | 2 | 2 | 0 |
| SUM | 3.500.000,75 | 3.500.000,75 | 3.500.000,75 | 0,00 |

**Pemasangan berhasil.** Partisi `bronze_promas.outstanding_gadai_20991230` tercatat di pg_inherits. Kedua baris cocok di seluruh 80 kolom, termasuk nol awal, teks panjang, OVD negatif, NULL, saldo masukan dan nominal 98765432109876543210,123456.

| Kasus | Harapan | Hasil aktual |
| --- | --- | --- |
| OSG_001 | Definisi induk dan staging sesuai mapping | 80 kolom cocok. Induk berpartisi LIST dengan PK tanggal dan ID serta FK batch_id. |
| OSG_002 | Penerapan ulang menjaga data | ID 10 di outstanding_gadai dan ID 11 di trans_gadai tetap ada dengan tanggal dan batch yang sama. |
| OSG_004 | SUM kosong dan seluruhnya NULL tetap NULL | (0, NULL) saat kosong dan (2, NULL) sebelum serta sesudah pemasangan. |
| OSG_005 | Lima kolom wajib menolak NULL | batch_id, as_of_date, idGadai, tanggalCair dan statusPinjaman masing-masing ditolak. |
| OSG_006–007 | ID unik per hari | Duplikat satu hari ditolak. ID sama diterima pada dua hari berbeda. |
| OSG_008 | Kode berulang dan NULL dapat disimpan | A01, A01, a01, NULL, NULL tersimpan. COUNT DISTINCT menghasilkan 2 kode non-NULL. |
| OSG_009 | UUID asing ditolak | ForeignKeyViolation melalui induk pada tanggal berpartisi. |
| OSG_010 | Tanggal salah menggagalkan pemasangan | CheckViolation. Induk 0 baris dan staging 1 baris setelah rollback ke savepoint. |
| SCH_001–002 | Migrasi dan visibilitas monitoring tetap berjalan | Data lama terjaga dan sesi kedua melihat status akhir sukses. |

## Keputusan dan pembersihan

- NUMERIC tanpa skala tetap menjaga pecahan data sintetis. Konversi dari DOUBLE MySQL belum diuji. Arti bisnis stle dan stleBuyback serta presisi final masih terbuka.
- PostgreSQL uji membedakan A01 dan a01. Kolasi MySQL belum dibandingkan. UNIQUE untuk noSbg per tanggal ditunda sampai aturan bisnis terkonfirmasi.
- Katalog pg_database menunjukkan 0 database dengan awalan gmn_test_ sebelum dan setelah tes. Fixture isolated menghapus database sementara beserta staging, partisi, monitoring dan data uji. Tidak ada DDL baru yang diterapkan ke datamart_dev. Tidak ada akses MySQL.
- Koleksi pytest berubah dari 250 menjadi 264 kasus. Angka ini menunjukkan cakupan tersedia. Hanya 16 kasus di atas yang dijalankan.

[Rincian tiap kasus dari pytest](20261229_193454_420748_pytest.md)
