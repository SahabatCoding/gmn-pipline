# Tahap 14 · MySQL lokal ke staging PostgreSQL

30 Desember 2026 · [Issue #49](https://github.com/SahabatCoding/gmn-pipline/issues/49) · Snapshot sintetis 27 Desember 2026

**28 lulus, 0 gagal, 0 error, 0 dilewati** dalam 80,98 detik pada [sesi khusus tahap 14](20261230_095344_857504_pytest.md). Cakupan meliputi 2 unit transaksi, 15 integrasi PostgreSQL dan 11 transfer lintas database. Durasi pytest mencakup setup dan cleanup.

## Reproduksi

Aktifkan virtual environment. Gunakan [konfigurasi MySQL lokal](../docs/testing/EXTRACT.md#menjalankan-tes-lokal) dan PostgreSQL lokal khusus uji dengan hak CREATEDB. Untuk sesi ini parameter TEST_MYSQL_* dipasang di proses tes setelah pemeriksaan loopback. Hanya pembaca fixture MySQL yang menyesuaikan ONLY_FULL_GROUP_BY.

```powershell
python -m pytest -q -p no:cacheprovider -o log_cli=false --tb=short tests/load/test_outstanding_copy.py tests/pipelines/test_outstanding_gadai.py
```

## Rekonsiliasi sebelum pembersihan

| Kasus | Kontrol (COUNT, SUM) | MySQL | Staging | Selisih | Metadata salah |
| --- | --- | --- | --- | --- | ---: |
| 100 baris | 100, 5050 | 100, 5050 | 100, 5050 | 0, 0 | 0 |
| 1.000 baris | 1000, 500500 | 1000, 500500 | 1000, 500500 | 0, 0 | 0 |
| Kosong | 0, NULL | 0, NULL | 0, NULL | 0, NULL | 0 |
| Seluruh pokok NULL | 2, NULL | 2, NULL | 2, NULL | 0, NULL | 0 |
| Nol dan NULL | 2, 0 | 2, 0 | 2, 0 | 0, 0 | 0 |
| Pecahan | 4, 13.375 | 4, 13.375 | 4, 13.375 | 0, 0 | 0 |
| 10.000 baris per ukuran batch | 10000, 50005000 | 10000, 50005000 | 10000, 50005000 | 0, 0 | 0 |

Titik pada tabel menunjukkan desimal. Pemeriksaan menggunakan `SUM("pokokAwal")`. Data diperiksa kembali melalui sesi kedua dengan cursor server. Semua nilai pada 80 kolom sesuai kontrol, termasuk UUID, tanggal, teks Unicode dan nol awal. Induk tetap kosong, tidak ada pemasangan partisi oleh pipeline outstanding. Untuk 1.000 baris dengan ukuran 300, jumlah kumulatif yang terlihat setelah COMMIT adalah 300, 600, 900 dan 1.000.

## Performa transfer 10.000 baris

| Ukuran | Commit | Agregasi (s) | SELECT (s) | Fetch (s) | COPY (s) | COMMIT (s) | Total (s) | Baris/s | RSS maks (MB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | 10 | 3.831481 | 0.789374 | 0.212836 | 0.358124 | 0.024062 | 5.285941 | 1891.8 | 69.29 |
| 5000 | 2 | 1.242503 | 0.797469 | 0.250755 | 0.444146 | 0.026039 | 2.831471 | 3531.7 | 75.61 |
| 10000 | 1 | 1.045086 | 2.190637 | 1.375646 | 0.357606 | 0.002152 | 5.048348 | 1980.8 | 84.20 |

Total termasuk penyiapan staging, koneksi, konversi dan validasi. Waktu extract dan load tidak dihitung dua kali. RSS merupakan sampel proses Python. Satu percobaan per ukuran dengan variasi waktu agregasi dan SELECT belum cukup untuk menetapkan ukuran optimal di produksi. Lihat laporan sesi khusus untuk RAM dan waktu tiap batch.

## Kegagalan yang diuji

- Kontrak kolom salah, induk hilang, staging lama dan partisi bernama lain menghentikan persiapan. Objek lama tetap ada.
- ID ganda dan NULL ditolak tanpa sisa batch gagal. Simulasi COPY keempat ditolak setelah tiga commit, menyisakan tepat 3.000 baris. Tidak ada batch kelima.
- Simulasi COMMIT atau ROLLBACK tanpa konfirmasi memunculkan UnconfirmedBatch tanpa kirim ulang. Perubahan COUNT, SUM, UUID atau tanggal memicu kegagalan validasi.
- [Percobaan awal](20261230_094329_988854_pytest.md) menemukan satu baris dari buffer yang sempat terkirim setelah koneksi MySQL ditutup. Pemeriksaan sisa COUNT kini menolak batch terpotong sebelum COPY. [Uji ulang](20261230_094428_344128_pytest.md) dan sesi terakhir menyisakan dua baris dari commit pertama. Staging tidak dinyatakan valid.

## Regresi dan cleanup

Koleksi bertambah dari 304 menjadi 332. [Regresi lengkap](20261230_095201_827450_pytest.md) memakai `pytest --strict-markers -q --tb=short -p no:cacheprovider -o log_cli=false` lewat pytest.main pada klaster PostgreSQL terpisah dan MySQL sementara dengan 45 transaksi untuk tes lama. Hasilnya 331 lulus dan 1 gagal. NTF_007 gagal karena proses anak Windows tidak dapat membuka skrip pemanggil dari stdin. [Uji ulang seluruh unit](20261230_095232_286315_pytest.md) dengan `python -m pytest -q -m unit --tb=short -p no:cacheprovider -o log_cli=false` dan basetemp unik meluluskan semua 132 kasus termasuk NTF_007. Tidak ada perubahan pada tes notifikasi.

Seluruh fixture tahap 14 menghapus database sementara setelah pemeriksaan, termasuk jalur gagal. Katalog akhir menunjukkan 0 database gmn_test_ di MySQL dan 0 di PostgreSQL. Klaster regresi sementara dihentikan dan dibersihkan. Tidak ada data dummy di datamart_dev milik pengguna, akses produksi atau notifikasi ke PIC.
