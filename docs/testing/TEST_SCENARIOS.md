# Mulai menguji GMN

GMN memindahkan transaksi gadai dari MySQL ke PostgreSQL. Bayangkan ada 45 transaksi di tabel `trans_gadai`. Kalau program membaca 20 baris sekaligus, ada tiga kelompok (*batch*) berisi **20, 20, dan 5 baris**. Bagaimana kita tahu lima baris terakhir ikut tersimpan?

[TRF_001 di bagian Pipelines](PIPELINES.md) memeriksa isi setiap baris dengan sumber tiruan. [E2E_001](E2E.md) menjalankan transfer antara dua database uji dan memeriksa jumlah baris serta total pinjaman.

## Coba satu tes tanpa database

Buka PowerShell di folder proyek. Jika ini pertama kalinya kamu menjalankan proyek, ikuti [langkah instalasi](../../README.md#instalasi).

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -k CFG_002 -v
```

`pytest` adalah alat yang menjalankan tes Python. `-k CFG_002` memilih satu skenario berdasarkan namanya. `-v` menampilkan nama tes dan hasilnya.

[Tes CFG_002](../../tests/core/test_config.py) mengatur port MySQL ke 3307 untuk sementara. Di kode, `assert values["MYSQL_PORT"] == "3307"` berarti “pastikan program membaca 3307”. Jika nilainya berbeda, pytest menunjukkan nilai yang diterima dan nilai yang diharapkan.

| Hasil di terminal | Artinya | Langkah berikutnya |
|---|---|---|
| `PASSED` | Hasil sesuai harapan. | Coba tes lain di komponen yang sama. |
| `FAILED` | Hasil berbeda atau ada kesalahan saat tes berjalan. | Cari baris bertanda `E` di bagian kegagalan. Misalnya, lihat [kolom staging_oid tidak ditemukan](E2E.md#kolom-staging_oid-tidak-ditemukan). |
| `ERROR` | Misalnya, pytest gagal menyiapkan atau membersihkan lingkungan tes. | Periksa pesan kesalahan pertama dan pengaturan yang dibutuhkan. |
| `SKIPPED` | Tes dilewati. | Tambahkan `-rs` untuk membaca alasannya. |
| `deselected` | Kasus lain tidak dipilih oleh perintahmu. | Wajar ketika memakai `-k` atau `-m`. |

Tes juga bisa **lulus saat transfer gagal**. Misalnya, [RDR_002](EXTRACT.md) sengaja membuat pembacaan kedua kehabisan waktu. Tes lulus jika program menjaga hasil kelompok pertama dan mencatat kegagalan kelompok kedua.

## Pilih bagian yang ingin dipelajari

Mulai dari [membaca sumber](EXTRACT.md), [menyalin data](LOAD.md), lalu [memeriksa hasil](VALIDATION.md). Kalau proses terhenti, lihat [catatan transfer](MONITORING.md) dan [cara memulihkan proses](RECOVERY.md).

Satu ID seperti `TRF_001` mewakili satu fungsi tes. Fungsi itu dicoba dengan 0, 7, 20, dan 45 baris, sehingga pytest menghitung empat kasus. **Unit** berarti tes bisa berjalan tanpa server database. **Integrasi** berarti tes menggunakan database uji.

| Komponen | Fungsi tes | Unit | Integrasi | Total kasus | Masih perlu diuji |
|---|---:|---:|---:|---:|---|
| [Core](CORE.md) | 29 | 56 | 32 | 88 | LCK-01, CON-01 |
| [Extract](EXTRACT.md) | 22 | 26 | 17 | 43 | EXT-01, EXT-02 |
| [Load](LOAD.md) | 29 | 2 | 54 | 56 | — |
| [Validation](VALIDATION.md) | 4 | 0 | 6 | 6 | VAL-01, NUM-01 |
| [Monitoring](MONITORING.md) | 9 | 0 | 12 | 12 | — |
| [Recovery](RECOVERY.md) | 30 | 29 | 47 | 76 | REC-01, RST-01 |
| [Notifications](NOTIFICATIONS.md) | 13 | 13 | 6 | 19 | NTF-01 |
| [Pipelines](PIPELINES.md) | 22 | 11 | 47 | 58 | — |
| [E2E](E2E.md) | 1 | 0 | 1 | 1 | MAP-01 |
| [Performance](PERFORMANCE.md) | 0 | 0 | 0 | 0 | PRF-01 |
| **Total** | **159** | **137** | **222** | **359** | **11** |

Kode seperti `EXT-01` menandai usulan pengujian yang belum lengkap. Tanda — berarti audit belum mencatat kekurangan di bagian itu. P0 diprioritaskan karena data bisa salah, P1 berkaitan dengan ketahanan proses, dan P2 mencakup kecepatan atau layanan luar.

## Menjalankan lebih banyak tes

`-m` memilih label tes, sedangkan `-q` meringkas tampilan. Perintah berikut tidak membutuhkan server.

```powershell
# Tampilkan daftar tanpa menjalankan tes
python -m pytest --collect-only -q

# Jalankan semua tes unit
python -m pytest -m unit -q

# Jalankan tes unit di satu folder
python -m pytest tests/core/ -m unit -v
```

## Database uji

**Sebelum menjalankan tes integrasi**, periksa alamat server dan port di pengaturan proyek. Nama `datamart_dev` saja belum menjamin kamu terhubung ke server uji. Perintah tanpa filter juga menjalankan tes integrasi.

1. Siapkan MySQL khusus uji dengan tabel InnoDB `trans_gadai`. Di PostgreSQL uji, gunakan database `datamart_dev` dengan struktur tabel dari [schema.sql](../../sql/schema.sql). Jika memakai database lama, lihat [cara memeriksa kolom](E2E.md#kolom-staging_oid-tidak-ditemukan).
2. Gunakan lingkungan tanpa sisa tabel sementara dan tanpa partisi untuk hari ini serta 30–31 Desember 2099. Jangan jalankan dua pengujian lengkap bersamaan pada database yang sama.
3. Beberapa tes [membuat database sementara](../../tests/support/database.py) untuk memeriksa hasil melalui dua koneksi. Jika akun tidak punya izin membuat database, tes tersebut dilewati. Tes lain [membatalkan perubahan dan memeriksa sisa data](../../tests/support/staging.py). Nomor urut ID bisa tetap bertambah.

```powershell
# Satu file, lalu satu contoh tes dari file tersebut
python -m pytest tests/extract/test_reader.py -v
python -m pytest -k RDR_002 -v

# Tes integrasi berprioritas tinggi
python -m pytest -m "integration and critical" -v

# Transfer antara kedua database
python -m pytest -m e2e -v

# Semua tes, termasuk integrasi
python -m pytest tests --strict-markers -q -ra
```

Satu tes boleh punya beberapa label. Misalnya, tes `e2e` juga termasuk `integration`. Tujuh [tes beban](PERFORMANCE.md) dihitung sekali di komponen masing-masing, tiga di Extract dan empat di Pipelines. Tahap 13, [tahap 14](PIPELINES.md#transfer-outstanding-tahap-14) dan [tahap 15](PIPELINES.md#publikasi-outstanding-tahap-15) menggunakan [MySQL lokal](EXTRACT.md#menjalankan-tes-lokal). Tes notifikasi menggunakan pengirim tiruan. [Program manual di folder utama](../../test_notification.py) bisa mengirim pesan sungguhan.

## Membaca laporan

Setelah tes dijalankan, cari lokasi laporan di akhir keluaran terminal. File `report/*_pytest.md` memuat hasil setiap kasus. Perintah `--collect-only` hanya mendata tes. Untuk laporan XML bagi sistem pengujian otomatis, tambahkan `--junitxml=report/pytest.xml`.

Untuk membandingkan hasil dengan indeks, jalankan suite lengkap tanpa filter dan periksa jumlah kasus yang lulus, gagal, mengalami error, atau dilewati. Gunakan MySQL 8.0 dan PostgreSQL 18 terpisah dengan 45 transaksi buatan agar hasil mudah dibandingkan.

Lihat [panduan menambah dan memperbarui tes](../../AGENTS.md) saat mengubah kode.

## Tes pilihan di luar 359 kasus rutin

[E2E_002 di panduan E2E](E2E.md#e2e_002--telegram-setelah-tiga-percobaan-ulang-gagal) menguji notifikasi setelah tiga percobaan ulang gagal. Jalankan file secara eksplisit. Pesan Telegram asli hanya dikirim jika opsi `--send-test-telegram` ditambahkan.
