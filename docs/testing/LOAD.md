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

## [test_outstanding_gadai.py](../../tests/load/test_outstanding_gadai.py)

Tahap 12 menguji skema PostgreSQL `bronze_promas.outstanding_gadai` secara terpisah dari pipeline `trans_gadai`. Fixture `isolated` memerlukan hak CREATEDB di server PostgreSQL uji dan membuat database sementara per kasus. Data sintetis hanya masuk ke database tersebut. Fixture menghapusnya setelah tes, termasuk saat pemeriksaan gagal.

```powershell
python -m pytest -v -s tests/load/test_outstanding_gadai.py
```

Urutan tabel terdiri dari `batch_id`, `as_of_date`, `"idGadai"` dan [77 kolom bisnis](https://github.com/SahabatCoding/gmn-pipline/blob/c312b78b966d731b19235241c3c908dbd8719b4a/docs/tahap-11/mapping.md). Tahap 12 menetapkan `trans_payctrl.idGadai` sebagai sumber ID teknis. Nominal memakai NUMERIC tanpa skala tetap sampai batas presisi disepakati. Tipe hasil ekspresi MySQL serta arti nominal `stle` dan `stleBuyback` masih perlu dikonfirmasi. Keunikan `"noSbg"` per tanggal belum ditetapkan karena aturan bisnis dan kesetaraan kolasi sumber belum terkonfirmasi.

| ID | Kasus | Kondisi dan tindakan | Bukti yang diharapkan |
|---|---:|---|---|
| `OSG_001` | 1 | Bandingkan katalog induk dan staging dengan daftar kolom | 80 nama, posisi, tipe dan aturan NULL cocok. Induk memiliki LIST, PK dan FK yang sesuai. |
| `OSG_002` | 1 | Terapkan ulang skema setelah menyimpan data di kedua tabel | Baris pada trans_gadai dan outstanding_gadai tetap utuh. |
| `OSG_003` | 1 | COPY dua baris lengkap ke staging, pasang dan ganti nama partisi | Katalog mencatat partisi. Seluruh nilai cocok, COUNT 2 dan SUM pokokAwal 3.500.000,75. |
| `OSG_004` | 1 | Bandingkan staging kosong dengan dua pokok NULL | COUNT berubah dari 0 ke 2. SUM tetap NULL, termasuk setelah pemasangan. |
| `OSG_005` | 5 | Kosongkan masing-masing kolom wajib di staging | PostgreSQL menolak NULL pada kolom yang diuji. |
| `OSG_006` | 1 | Ulangi ID dengan noSbg berbeda pada hari yang sama | PK menolak duplikat dan menyisakan satu baris. |
| `OSG_007` | 1 | Gunakan ID yang sama untuk dua tanggal | Setiap partisi memuat satu baris. |
| `OSG_008` | 1 | Simpan noSbg berulang, variasi kapitalisasi dan dua NULL | Semua nilai utuh. Catat jumlah kode berbeda menurut kolasi lokal. |
| `OSG_009` | 1 | Masukkan UUID yang tidak ada di monitoring setelah partisi terpasang | FK pada induk menolak UUID. LIKE INCLUDING ALL tidak menyalin FK ke staging mandiri. |
| `OSG_010` | 1 | Pasang staging yang memuat tanggal di luar batas partisi | Pemasangan gagal. Savepoint memulihkan transaksi, induk kosong dan staging tetap berisi satu baris. |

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
