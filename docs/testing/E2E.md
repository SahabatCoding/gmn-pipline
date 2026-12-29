# Menguji transfer dari awal sampai akhir (E2E)

[← Panduan utama](TEST_SCENARIOS.md)

Tes *end-to-end* (E2E) membaca MySQL dan menulis ke PostgreSQL sungguhan di lingkungan uji. Tujuannya memastikan semua bagian bekerja bersama.

## Apa yang tersisa setelah tes selesai?

Contoh dari tes `E2E_001` pada tabel `trans_gadai`.

1. **Kondisi awal.** Siapkan tabel sumber dan pilih lingkungan uji dengan tanggal tujuan yang belum terpakai.
2. **Yang dilakukan tes.** Program memindahkan data, memeriksa jumlah baris, total pinjaman, urutan kelompok, dan status. Tes kemudian membatalkan perubahan dengan `ROLLBACK`.
3. **Hasil yang diharapkan.** Hasil sempat terlihat di dalam transaksi uji. Setelah pembatalan, tidak ada baris milik transfer uji yang tertinggal. [Tes penyimpanan](LOAD.md) dan [tahap akhir](PIPELINES.md) memeriksa perubahan yang benar-benar disimpan.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k E2E_001 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/e2e/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_transfer_database.py](../../tests/e2e/test_transfer_database.py)

Memakai kedua database uji · Alur lengkap · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `E2E_001` | 1 | Program memindahkan transaksi dari MySQL sampai ke PostgreSQL | Jumlah baris, total pinjaman, urutan kelompok, dan status sesuai. Setelah tes selesai, data uji tidak tertinggal. |

## Apa yang masih perlu diuji?

**MAP-01 · P0 · Baru diuji sebagian**

Masukkan teks beraksen, nilai kosong, dan tanggal berbeda di MySQL uji. Bandingkan setiap kolom PostgreSQL dengan data awal untuk idGadai yang sama agar kolom tertukar bisa terdeteksi.

## Kolom staging_oid tidak ditemukan

Jika ada pesan `UndefinedColumn: column "staging_oid" does not exist`, koneksi ke PostgreSQL sudah berhasil. Saat [menyiapkan tabel sementara](../../etl/pipelines/transfer.py#L230), GMN mencoba menyimpan nomor identitas tabel itu di `etl_monitoring.monitoring.staging_oid`. PostgreSQL tidak menemukan kolomnya sehingga transfer berhenti sebelum menyalin kelompok pertama.

1. Buka alat SQL yang biasa kamu pakai, misalnya pgAdmin. Pilih server dan database uji yang sama dengan pengaturan GMN.
2. Jalankan pemeriksaan berikut. Perintah ini hanya membaca struktur tabel.

```sql
SELECT current_database();

SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'etl_monitoring'
  AND table_name = 'monitoring'
  AND column_name = 'staging_oid';
```

3. Jika hasil kedua kosong, pastikan akun bisa melihat tabel itu. Bandingkan strukturnya dengan [schema.sql](../../sql/schema.sql#L46). Versi lama juga bisa kekurangan kolom untuk percobaan ulang dan pembersihan.
4. Untuk memperbarui **database uji**, pastikan tidak ada transfer aktif dan cadangkan data yang masih dibutuhkan. Buka [sql/schema.sql](../../sql/schema.sql) di alat SQL tadi dan jalankan seluruh file dengan akun yang berwenang. Skrip mengubah struktur tabel dan mengisi kode transfer lama yang masih kosong.
5. Ulangi pemeriksaan. Jika kolom sudah terlihat dengan tipe `oid`, coba lagi di PowerShell dengan `python -m pytest tests/e2e/ -v`.

Pesan `PytestCacheWarning` berkaitan dengan penyimpanan riwayat pytest di komputer. Menonaktifkan cache tidak menambah kolom PostgreSQL.

## E2E_002 · Telegram setelah tiga percobaan ulang gagal

[Tes khusus Telegram](../../tests/e2e/live_telegram.py) berjalan hanya jika nama file dipilih secara langsung. Tes ini terpisah dari 250 kasus rutin. Gunakan PostgreSQL uji dengan izin membuat database sementara.

1. Tes meniru gangguan koneksi MySQL. Server MySQL asli tetap berjalan.
2. Program mencoba sekali lalu mengulang tiga kali tanpa jeda. PostgreSQL sementara mencatat empat status `FAILED`.
3. Setelah batas tercapai, aplikasi menghasilkan satu kejadian `RETRY_EXHAUSTED`. Tes memeriksa isi pesan, jumlah pengiriman, dan status `SENT`.

Untuk latihan tanpa mengirim pesan, jalankan perintah ini. Pengirim tiruan juga menghasilkan status SENT dalam simulasi.

```powershell
python -m pytest tests/e2e/live_telegram.py -v
```

**Perintah berikut mengirim satu pesan Telegram sungguhan** ke tujuan di `.env`. Pastikan notifikasi aktif, kanal TELEGRAM, dan tujuan memang ditunjuk untuk menerima tes. Setiap eksekusi memakai antrean terpisah. Pengiriman pesan hanya dicoba sekali.

```powershell
python -m pytest tests/e2e/live_telegram.py -v --send-test-telegram
```

Pytest menampilkan lokasi laporan lokal di akhir pengujian. Untuk pengiriman sungguhan, cocokkan waktu dan jumlah pesan bertanda `[TES]` di chat penerima. Hasil simulasi hanya membuktikan bahwa pengirim tiruan menerima pesan.
