# Menyalin data ke PostgreSQL (LOAD)

[← Panduan utama](TEST_SCENARIOS.md)

GMN menyalin baris ke tabel sementara (*staging*) dengan perintah `COPY`. Setelah lolos pemeriksaan, tabel itu menjadi bagian dari tabel utama untuk tanggal tertentu (*partisi*).

## Apakah satu duplikat membatalkan semua data?

Contoh dari tes `CPY_001` pada tabel `trans_gadai`.

1. **Kondisi awal.** Kelompok pertama berisi 20 transaksi yang valid.
2. **Yang dilakukan tes.** Kelompok kedua berisi dua baris. Salah satunya memakai kunci yang sudah ada.
3. **Hasil yang diharapkan.** Database menolak kelompok kedua. Tabel sementara masih berisi 20 baris pertama dan tabel utama belum menerima baris baru.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k CPY_001 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/load/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_atomic_batch.py](../../tests/load/test_atomic_batch.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `TXB_001` | 1 | Program menyimpan kelompok penuh dan kelompok terakhir yang lebih kecil | Koneksi kedua melihat data dan status sukses setelah perubahan disimpan bersama. |
| `TXB_002` | 6 | Pembacaan, penyalinan, pembaruan status, atau penyimpanan gagal | Kelompok sebelumnya yang sudah tersimpan tetap utuh. |
| `TXB_003` | 1 | Program gagal mencatat waktu atau memori tambahan | Status kelompok yang sudah berhasil tetap sukses. |

## [test_copy.py](../../tests/load/test_copy.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `CPY_001` | 1 | Ada kunci ganda pada kelompok kedua | Hanya 20 baris dari kelompok pertama yang tersisa di tabel sementara. |
| `CPY_002` | 1 | Data selesai disalin, tetapi penulisan status sukses gagal | Program membatalkan salinan kelompok itu agar data dan status tetap sesuai. |

## [test_partition.py](../../tests/load/test_partition.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `PRT_001` | 1 | Baris yang sama dikirim untuk dua tanggal berbeda | Kedua tanggal boleh memiliki data itu. Pengiriman ulang untuk tanggal yang sudah selesai ditolak. |

## [test_staging.py](../../tests/load/test_staging.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `STG_001` | 3 | batch_id, as_of_date, atau idGadai kosong (NULL) | Database menolak baris yang kehilangan kolom wajib. |
| `STG_002` | 2 | idGadai atau noSbg muncul dua kali pada tanggal yang sama | Database menolak duplikat. |
| `STG_003` | 1 | Tabel sementara dari proses sebelumnya masih ada | Program berhenti sebelum membaca MySQL. |
