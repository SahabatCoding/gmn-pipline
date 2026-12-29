# Memeriksa kecocokan data (VALIDATION)

[← Panduan utama](TEST_SCENARIOS.md)

GMN menghitung jumlah baris (`COUNT`) dan total pinjaman (`SUM`). Program juga mengecek tanggal dan kode unik transfer (`UUID`). `NULL` berarti nilai tidak tersedia. Nilai ini berbeda dari angka nol.

## Jumlah dan total sama, apakah data pasti benar?

Contoh dari tes `VAL_003` pada tabel `trans_gadai`.

1. **Kondisi awal.** Dua baris disiapkan untuk satu transfer.
2. **Yang dilakukan tes.** Tes mengganti kode transfer saat menyalin kedua baris. Jumlah dan nominalnya tetap sama.
3. **Hasil yang diharapkan.** Status menjadi `FAILED` pada tahap `VALIDATION`. Baris tetap berada di tabel sementara. Kode yang salah bisa terdeteksi, tetapi perubahan nominal yang saling menutup masih perlu diuji di VAL-01.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k VAL_003 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/validation/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_aggregates.py](../../tests/validation/test_aggregates.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `VAL_001` | 1 | Baris yang noSbg-nya kosong hilang saat disalin | Program tetap mendeteksi satu baris hilang dan menahan data. |
| `VAL_002` | 3 | Total pinjaman berbeda atau hanya salah satu total bernilai NULL | Tabel sementara tetap tersedia untuk diperiksa. |
| `VAL_003` | 1 | Kode transfer salah meski jumlah dan total sesuai | Program menolak memasukkan data ke tabel utama. |

## [test_batches.py](../../tests/validation/test_batches.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `VBT_001` | 1 | Program mencari catatan transfer yang tidak ada | Pemeriksaan berhenti dan melaporkan kesalahan. |

## Apa yang masih perlu diuji?

**VAL-01 · P0 · Belum ada tes langsung**

Ubah dua pinjaman dari 100 dan 200 menjadi 150 dan 150. Totalnya tetap 300. Bandingkan tiap pinjaman berdasarkan idGadai. Jika kasus ini harus menghentikan transfer, aturan pemeriksaan di aplikasi juga perlu ditambah.

**NUM-01 · P0 · Baru diuji sebagian**

Coba nominal 0,1 dan 0,2, nilai besar, serta data dengan semua pinjaman kosong. Sepakati aturan pembulatan untuk tipe DOUBLE PRECISION, lalu periksa setiap nominal dan total di kedua database.
