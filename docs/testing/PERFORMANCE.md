# Mengukur kecepatan transfer (PERFORMANCE)

[← Panduan utama](TEST_SCENARIOS.md)

**OSX_017** menguji extract MySQL lokal untuk 10.000 gadai sintetis dengan ukuran batch 1.000, 5.000 dan 10.000. Ketiga kasus dihitung di bagian [Extract](EXTRACT.md). Gunakan [tes outstanding](../../tests/extract/test_outstanding_gadai.py) setelah mengatur TEST_MYSQL_* khusus loopback.

```powershell
python -m pytest -v -s tests/extract/test_outstanding_gadai.py -m performance
```

Setiap kasus memakai data kontrol identik dengan COUNT 10.000 dan SUM 50.005.000. Harapkan 10, 2 dan 1 batch. Laporan memisahkan agregasi, execute detail, waktu dari awal SELECT sampai baris pertama, fetch per batch, RSS proses Python dan laju baris per detik. Waktu baris pertama mencakup execute. RSS maksimum berasal dari sampel yang teramati. Waktu extract mencakup koneksi dan pemrosesan konsumen, di luar setup dan cleanup fixture.

Jika SQL ditolak sebelum data diterima, laporkan kegagalan. Jangan gunakan durasi pytest atau cursor tiruan sebagai angka performa MySQL. PRF-01 tetap terbuka untuk verifikasi dan beban yang lebih besar.

Misalnya, jika 10.000 baris selesai dalam 20 detik, kecepatan rata-rata adalah 500 baris per detik. Ini contoh perhitungan. Saat membandingkan dua ukuran kelompok, gunakan mesin dan data yang sama agar hasilnya bisa dibandingkan.

## Transfer ke staging PostgreSQL

[OST_003](../../tests/pipelines/test_outstanding_gadai.py) mengukur transfer lengkap 10.000 baris hingga validasi staging. Ukuran batch 1.000, 5.000 dan 10.000 menghasilkan 10, 2 dan 1 commit. Target COUNT 10.000 dan SUM 50.005.000. Ketiga kasus dihitung di Pipelines.

```powershell
python -m pytest -v -s tests/pipelines/test_outstanding_gadai.py -m performance
```

Laporan memisahkan agregasi, SELECT, fetch, COPY dan COMMIT. Total diukur dari awal persiapan staging hingga koneksi ditutup. Jangan menambahkan waktu load ke `Result.elapsed` milik extract karena callback sudah termasuk. RSS diambil dari proses Python setelah fetch dan setelah commit. Angka ini menunjukkan sampel memori proses, bukan pemakaian server. Pembuatan data sintetis, pemeriksaan ulang 80 kolom dan cleanup berada di luar timer transfer.

## Publikasi partisi outstanding

[OPF_003](../../tests/pipelines/test_outstanding_finalization.py) menambahkan satu kasus beban di Pipelines. Gunakan 10 batch berisi masing-masing 1.000 baris. Harapkan COUNT 10.000 dan SUM 50.005.000 melalui induk, dengan 80 kolom cocok per ID. Laporan mencatat waktu lock, katalog, validasi, ATTACH, RENAME, verifikasi, COMMIT, total finalisasi dan total transfer. Total transfer sudah mencakup finalisasi.

```powershell
python -m pytest -v -s tests/pipelines/test_outstanding_finalization.py -m performance
```

## Apa yang masih perlu diuji?

**PRF-01 · P2 · Baru diuji sebagian**

Uji 10 ribu, 100 ribu, dan 1 juta baris. Ubah jumlah baris per kelompok. Catat lama proses, jumlah baris per detik, dan penggunaan RAM tertinggi. Tentukan dulu batas yang dianggap cukup cepat.
