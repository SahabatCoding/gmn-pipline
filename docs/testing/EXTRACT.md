# Membaca transaksi dari MySQL (EXTRACT)

[← Panduan utama](TEST_SCENARIOS.md)

GMN menghitung jumlah transaksi dan total pinjaman, lalu membaca baris dalam kelompok kecil (*batch*). **Snapshot** berarti semua pembacaan melihat keadaan data pada saat yang sama, walaupun sumber kemudian berubah.

## Apa yang terjadi jika pembacaan kedua terlalu lama?

Contoh dari tes `RDR_002` pada tabel `trans_gadai`.

1. **Kondisi awal.** Sumber tiruan memiliki 21 baris. Program bisa membaca paling banyak 20 baris sekaligus.
2. **Yang dilakukan tes.** Pembacaan pertama mengembalikan 20 baris. Saat meminta satu baris terakhir, waktu tunggu habis (`TimeoutError`).
3. **Hasil yang diharapkan.** Kelompok pertama tetap `SUCCESS` dengan 20 baris. Kelompok kedua `FAILED` dengan nol baris pada tahap `EXTRACT`. Tes lulus jika kedua catatan ini tepat, meski transfer gagal.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k RDR_002 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/extract/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_aggregates.py](../../tests/extract/test_aggregates.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `AGG_001` | 1 | MySQL gagal menghitung jumlah baris atau total pinjaman | Program mencatat kegagalan di SOURCE_AGGREGATION tanpa membocorkan kata sandi. |

## [test_reader.py](../../tests/extract/test_reader.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `RDR_001` | 1 | Pembacaan pertama gagal | Status berubah dari RUNNING menjadi FAILED. Jumlah baris yang berhasil dibaca adalah nol. |
| `RDR_002` | 1 | Waktu tunggu habis saat membaca kelompok kedua | Kelompok pertama tetap sukses. Program menandai kelompok kedua gagal. |

## [test_outstanding_gadai.py](../../tests/extract/test_outstanding_gadai.py)

Tahap 13 membaca [SQL outstanding](../../sql/mysql/outstanding_gadai.sql) lewat [modul extract](../../etl/extract/outstanding_gadai.py). Fungsi `extract(connect, consume, batch_size=..., as_of_date=...)` membuka koneksi baru dari `connect`, mengirim setiap batch ke `consume(rows, info)` dan menutup sesi setelah selesai. Kembalikan `False` untuk menghentikan pembacaan. Saat tanggal kosong, berikan `zone` berupa tzinfo. Tes H-1 memakai UTC+7. Zona bisnis operasional belum diputuskan.

SELECT mempertahankan 77 alias dari [issue #43](https://github.com/SahabatCoding/gmn-pipline/issues/43) dan menambahkan idGadai di awal. Satu snapshot REPEATABLE READ memakai tanggal yang sama untuk agregat dan semua batch. COUNT mencakup semua baris. SUM memakai pokokAwal di posisi 47 dan mengabaikan NULL. Perbandingan Decimal dari representasi teks nilai DOUBLE dilakukan tanpa toleransi. Selisih pecahan sekecil apa pun dilaporkan sebagai kegagalan sampai aturan presisi disepakati.

### Menjalankan tes lokal

Jalankan unit tanpa database. Untuk integrasi, gunakan akun khusus MySQL lokal dengan hak membuat dan menghapus database sementara. Tetapkan `TEST_MYSQL_HOST` (bawaan 127.0.0.1), `TEST_MYSQL_PORT` (3306), `TEST_MYSQL_USER` dan `TEST_MYSQL_PASSWORD` di lingkungan proses atau .env lokal. Nama host yang diterima hanya 127.0.0.1, localhost atau ::1. Tidak ada fallback ke MYSQL_* milik pipeline. Kredensial yang belum disiapkan membuat tes integrasi dilewati.

```powershell
python -m pytest -v tests/extract/test_outstanding_gadai.py -m unit
python -m pytest -v -s tests/extract/test_outstanding_gadai.py -m "integration and not performance"
python -m pytest -v -s tests/extract/test_outstanding_gadai.py -m performance
```

[Fixture MySQL](../../tests/support/outstanding_mysql.py) membuat `gmn_test_<uuid>` untuk satu kasus, mengisi [22 tabel InnoDB](../../tests/support/outstanding_mysql.sql), lalu menghapus database tersebut dalam finally dan memeriksa katalog. Struktur minimum memakai kolom terkait, kunci dan indeks yang relevan. Kolasi, indeks lain, lebar sebagian integer dan distribusi data perusahaan tidak direplikasi. Staging dan PostgreSQL tidak digunakan.

Khusus pembaca database sementara, fixture menghapus `ONLY_FULL_GROUP_BY` dari mode sesi sebelum membuka snapshot. Mode lainnya dipertahankan. Pengaturan berakhir saat koneksi ditutup. Sesi admin, penulis data sintetis, koneksi pipeline dan konfigurasi global tetap memakai pengaturan masing-masing.

Tanpa penyesuaian ini MySQL lokal menolak `S.tglAwal` dengan error 1055 karena TCicilan mengelompokkan baris per ID tanpa menentukan satu tanggal. SQL asli tetap utuh. Nilai nonagregat yang berbeda dalam satu kelompok masih dapat dipilih secara tidak deterministik. Kecocokan COUNT dan SUM tidak memverifikasi pilihan tersebut atau membuktikan bahwa mode produksi sama.

| ID | Kasus | Kontrol |
|---|---:|---|
| OSX_001 | 1 | Lokasi file, tanggal manual, sumber SQL tunggal dan cursor streaming |
| OSX_002–003 | 6 | H-1 lintas tahun dan bulan, tanggal salah atau zona belum tersedia |
| OSX_004 | 3 | Alias hilang, tertukar atau ganda ditolak walau hasil kosong |
| OSX_005 | 5 | Urutan dan jumlah ID untuk batch pendek, penuh, sisa dan 10.000 baris tiruan |
| OSX_006 | 4 | Kosong, seluruh pokok NULL, nol dan pecahan |
| OSX_007 | 3 | COUNT atau SUM berbeda, termasuk NULL satu sisi |
| OSX_008–011 | 4 | Putus koneksi, pembatalan, host luar dan selisih presisi DOUBLE |
| OSX_012 | 2 | 100 dan 1.000 pinjaman aktif. Ukuran 300 menghasilkan 300, 300, 300, 100 |
| OSX_013 | 1 | Filter cair, lunas, WO dan NULL menyisakan dua ID dengan SUM 3.500 |
| OSX_014 | 1 | Dua pendanaan, jadwal dan TCicilan menghasilkan saldo 340 sesuai rumus asli. Pokok awal tetap 1.000 |
| OSX_015 | 4 | Ulangi batas nominal pada MySQL |
| OSX_016 | 1 | Koneksi kedua mengubah nominal sesudah agregasi. Snapshot awal tetap 3.500 dan snapshot baru 4.500 |
| OSX_017 | 3 | [Pengukuran 10.000 baris](PERFORMANCE.md) |
| OSX_018 | 1 | Kegagalan buatan setelah setup tetap membersihkan database |
| OSX_019 | 1 | Bandingkan mode global, sesi kontrol dan sesi baru dengan mode awal selama dan setelah pengujian pembaca |

OSX_001–011 merupakan 26 kasus unit. OSX_012–019 merupakan 14 kasus integrasi. OSX_016 mencakup UPDATE untuk EXT-01 dan OSX_007 menguji deteksi selisih COUNT untuk EXT-02 pada modul baru. Audit pipeline lama tetap terbuka.

## Apa yang masih perlu diuji?

**EXT-01 · P0 · Baru diuji sebagian**

Setelah GMN menghitung total, gunakan koneksi MySQL kedua untuk menambah, mengubah, atau menghapus baris. Uji tiap tindakan terpisah. Pembacaan lama harus tetap melihat data awal. Pembacaan baru harus melihat perubahan.

**EXT-02 · P1 · Baru diuji sebagian**

Buat fungsi pembaca mengembalikan jumlah baris yang salah tanpa melaporkan kesalahan. Jika tersisa lima baris tetapi hanya empat yang diterima, program seharusnya menghentikan transfer.
