# Pemeriksaan koneksi MySQL dan PostgreSQL

Gunakan Python untuk memeriksa akses ke MySQL (sumber) dan PostgreSQL (tujuan). Perintah ini menjalankan `SELECT 1` di setiap database lalu menutup koneksi.

## Instalasi

Jalankan dari folder proyek di PowerShell. Proyek ini diuji dengan Python 3.14.

```powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

## Konfigurasi lokal

Siapkan dua server aktif dan akun yang dapat mengakses database yang dituju. Isi `.env` dengan pengaturan berikut.

| MySQL | PostgreSQL | Nilai |
| --- | --- | --- |
| MYSQL_HOST | POSTGRES_HOST | Alamat server, misalnya `127.0.0.1` |
| MYSQL_PORT | POSTGRES_PORT | Port server, biasanya 3306 dan 5432 |
| MYSQL_DATABASE | POSTGRES_DATABASE | Nama database yang sudah tersedia |
| MYSQL_USER | POSTGRES_USER | Nama pengguna |
| MYSQL_PASSWORD | POSTGRES_PASSWORD | Kata sandi akun |

Jika PostgreSQL mengizinkan koneksi tanpa kata sandi, biarkan `POSTGRES_PASSWORD=` kosong atau hapus baris tersebut. Jika server meminta kata sandi, isi `POSTGRES_PASSWORD`. Semua pengaturan lainnya wajib diisi.

Variabel lingkungan sistem mengungguli nilai di `.env`, termasuk jika nilainya kosong. Simpan kredensial hanya di lingkungan lokal. Git mengabaikan `.env`.

## Pengujian

Jalankan `python -m pytest -q tests/test_config.py tests/test_connections.py` untuk menguji konfigurasi dan penanganan kegagalan tanpa server database.

Jalankan `python check_connections.py` untuk memeriksa kedua server dengan batas waktu koneksi lima detik per server. Kode keluar 0 berarti keduanya berhasil.

```text
MySQL: OK
PostgreSQL: OK
```

Jika salah satu gagal, perintah tetap memeriksa server lainnya dan mengembalikan kode keluar 1. Contoh hasil jika `MYSQL_PORT` diisi 0 saat PostgreSQL tersedia:

```text
MySQL: GAGAL - MYSQL_PORT harus berupa angka 1-65535
PostgreSQL: OK
```

Jika koneksi gagal, periksa status server, alamat, port, nama database, dan kredensial untuk database yang dilaporkan.

## Hasil uji tahap 2

Pengujian lokal menggunakan server sementara MySQL 8.0 dan PostgreSQL 18.

| Skenario | MySQL | PostgreSQL | Kode keluar |
| --- | --- | --- | --- |
| Konfigurasi valid | OK | OK | 0 |
| Port MySQL 0 | Gagal validasi | OK | 1 |
| Kata sandi MySQL salah | Gagal terhubung | OK | 1 |
| Kata sandi PostgreSQL salah | OK | Gagal terhubung | 1 |

## Tahap 3 — Monitoring agregat MySQL

Atur `MYSQL_DATABASE` di `.env` ke database yang berisi tabel `trans_gadai` dan `POSTGRES_DATABASE=datamart_dev`. Jalankan [sql/schema.sql](sql/schema.sql) di `datamart_dev` untuk menyiapkan tabel `etl_monitoring.monitoring`.

Jalankan `python -m pytest -v` dengan kedua server aktif. Tes integrasi membaca agregat dari MySQL, memeriksa hasil insert di PostgreSQL, lalu menjalankan `ROLLBACK` dan memastikan ID uji sudah tidak ditemukan. Nomor urut ID dapat melompat setelah pengujian.

Untuk menyimpan satu baris secara permanen, jalankan `python monitoring.py`. Kolom `source_count` berisi `COUNT(noSbg)` dan `source_sum` berisi `SUM(nilaiPinjaman)`. Status awalnya `PENDING`.

## Transfer harian ke partisi PostgreSQL

Jalankan [sql/schema.sql](sql/schema.sql) di `datamart_dev` untuk menyiapkan tabel induk sebelum transfer atau tes integrasi. Jalankan perintah berikut satu kali untuk tanggal data yang diinginkan.

```powershell
python staging.py --as-of-date 2026-12-24
```

Tanggal tersebut menjadi label seluruh isi `trans_gadai` dari satu snapshot MySQL. Setiap transfer membuat satu baris monitoring. Semua batch memakai UUID yang sama untuk data staging dan `monitoring.id` sebagai `monitoring_id` di `etl_monitoring.batch_runs`.

Atur jumlah maksimum baris per batch di `.env`, misalnya `BATCH_SIZE=1000`. Nilainya harus berupa bilangan bulat positif. Jika pengaturan ini tidak ada, transfer memakai 20 baris per batch. Perubahan berlaku saat perintah berikutnya dijalankan. Batch terakhir dapat berisi lebih sedikit baris.

Python mencatat `RUNNING`, membaca data, lalu menjalankan `COPY FROM STDIN` dan commit. Setelah itu, Python mengisi jumlah baris, durasi dalam detik, RSS proses dalam MiB (`memory_mb`), serta status `SUCCESS`. Nomor batch dimulai dari 1. Jumlah batch mengikuti `COUNT(*)` agar baris dengan `noSbg` kosong tetap terbaca.

Setelah batch terakhir, proses membandingkan `COUNT(noSbg)` dan `SUM(nilaiPinjaman)` dengan agregat staging. Hasil dan selisih disimpan di `etl_monitoring.monitoring`.

- Jika cocok, staging menjadi partisi `bronze_promas.trans_gadai_YYYYMMDD`. Sumber kosong menghasilkan partisi kosong tanpa pengukuran batch.
- Jika berbeda, perintah mengembalikan kode keluar 1 dan menyimpan `bronze_promas.staging_trans_gadai` untuk diperiksa bersama baris monitoring berdasarkan UUID yang ditampilkan.
- Jika staging masih ada atau tanggal sudah memiliki partisi, transfer berhenti.
- Jika pembacaan atau COPY gagal, batch tersebut tercatat `FAILED` dengan pesan kesalahan dan 0 baris. Batch sebelumnya tetap tersimpan di staging. Periksa hasilnya sebelum menjalankan ulang transfer.

Untuk menjalankan tes integrasi, pastikan staging tersedia untuk dibuat dan tanggal hari ini serta 30–31 Desember 2099 belum digunakan. Jalankan `python -m pytest -v`. Tes menggunakan savepoint dan rollback untuk membersihkan data dan partisi uji. Perintah `python -m pytest -v tests/test_transfer_database.py` menghasilkan laporan satu transfer langsung di `report/`, termasuk baris aktual `batch_runs` sebelum rollback dan hasil pemeriksaan setelahnya.
