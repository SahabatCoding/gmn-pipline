# Menjalankan tahapan transfer (PIPELINES)

[← Panduan utama](TEST_SCENARIOS.md)

*Pipeline* adalah urutan pekerjaan dari membaca sumber sampai menyediakan data untuk pengguna. GMN menyimpan perubahan dengan `COMMIT`. Jika terjadi kesalahan sebelum penyimpanan selesai, `ROLLBACK` membatalkan perubahan dalam transaksi itu.

## Bagaimana jika langkah terakhir gagal?

Contoh dari tes `TXF_003` pada tabel `trans_gadai`.

1. **Kondisi awal.** Program selesai menyalin tiga kelompok ke tabel sementara.
2. **Yang dilakukan tes.** Tes sengaja membuat satu langkah gagal, misalnya saat memperbarui status akhir.
3. **Hasil yang diharapkan.** Koneksi kedua tidak boleh melihat data baru yang baru selesai sebagian. Catatan transfer menunjukkan tahap yang gagal.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k TXF_003 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/pipelines/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_atomic_finalization.py](../../tests/pipelines/test_atomic_finalization.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `TXF_001` | 1 | Program menyelesaikan transfer | Koneksi lain melihat data akhir dan status sukses secara bersamaan. |
| `TXF_002` | 9 | Kelompok hilang, nomor lompat, status salah, jumlah atau total selisih, kode transfer atau tanggal salah | Program menahan data di tabel sementara. |
| `TXF_003` | 6 | Terjadi kesalahan saat memeriksa data, memasang atau mengganti nama tabel, memperbarui status, atau menyimpan hasil | Program membatalkan tahap akhir agar tidak ada hasil setengah jadi. |
| `TXF_004` | 1 | MySQL tidak berisi transaksi | Proses selesai tanpa membuat kelompok data. |
| `TXF_005` | 1 | Pencatatan durasi akhir gagal | Data yang sudah tersedia tetap bisa dibaca. |

## [test_batch_processing.py](../../tests/pipelines/test_batch_processing.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `BAT_001` | 1 | Program memproses setiap kelompok | Waktu dan penggunaan memori diukur pada tahap yang sesuai. |
| `BAT_002` | 1 | Ada tujuh baris dengan batas tiga baris per kelompok | Program membaca 3, 3, lalu 1 baris dan mencatat kemajuannya. |
| `BAT_003` | 1 | MySQL mengembalikan pesan kesalahan | Pesan yang ditampilkan menyembunyikan informasi sensitif. |
| `BAT_004` | 1 | Program tidak tahu apakah database sudah menyimpan kelompok terakhir | Program tidak menebak status kelompok tersebut. |

## [test_finalization_outcome.py](../../tests/pipelines/test_finalization_outcome.py)

Tanpa server database · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `FIN_001` | 2 | Koneksi terputus saat menyimpan atau membatalkan perubahan | Program tidak menimpa catatan transfer sebelum mengetahui hasilnya. |

## [test_transfer.py](../../tests/pipelines/test_transfer.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `TRF_001` | 4 | Sumber tiruan berisi 0, 7, 20, atau 45 baris | Seluruh kolom, termasuk nilai kosong, sesuai dengan data awal. Urutan kelompok, kemajuan, dan hasil pengukuran juga diperiksa. |
