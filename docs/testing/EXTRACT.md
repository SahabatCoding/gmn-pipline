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

## Apa yang masih perlu diuji?

**EXT-01 · P0 · Baru diuji sebagian**

Setelah GMN menghitung total, gunakan koneksi MySQL kedua untuk menambah, mengubah, atau menghapus baris. Uji tiap tindakan terpisah. Pembacaan lama harus tetap melihat data awal. Pembacaan baru harus melihat perubahan.

**EXT-02 · P1 · Baru diuji sebagian**

Buat fungsi pembaca mengembalikan jumlah baris yang salah tanpa melaporkan kesalahan. Jika tersisa lima baris tetapi hanya empat yang diterima, program seharusnya menghentikan transfer.
