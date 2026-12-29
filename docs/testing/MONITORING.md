# Melacak jalannya transfer (MONITORING)

[← Panduan utama](TEST_SCENARIOS.md)

Tabel `monitoring` menyimpan satu catatan untuk setiap proses. Tabel `batch_runs` mencatat hasil tiap kelompok baris (*batch*). Gunakan keduanya untuk mengetahui di mana proses berhenti.

## Apakah catatan lama aman setelah pembaruan?

Contoh dari tes `SCH_001` pada tabel `trans_gadai`.

1. **Kondisi awal.** Database uji memiliki satu catatan transfer dan satu catatan kelompok dengan bentuk tabel lama.
2. **Yang dilakukan tes.** Tes menjalankan pembaruan struktur tabel dua kali.
3. **Hasil yang diharapkan.** Kode transfer, jumlah baris, dan nomor kelompok tetap sama. Kolom pengukuran yang dulu belum ada tetap kosong (`NULL`). Status yang tidak dikenal ditolak.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k SCH_001 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/monitoring/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_batch_runs.py](../../tests/monitoring/test_batch_runs.py)

Memakai database uji

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `MBR_001` | 3 | Nomor kelompok, jumlah baris, atau status tidak valid | Database menolak catatan itu. |
| `MBR_002` | 1 | Catatan transfer induk tidak ada atau nomor kelompok sudah dipakai | Database menolak catatan kelompok. |

## [test_schema.py](../../tests/monitoring/test_schema.py)

Memakai database uji

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `SCH_001` | 1 | Struktur tabel lama diperbarui dua kali | Data lama tetap utuh dan database tetap menolak status yang tidak dikenal. |
| `SCH_002` | 1 | Program akan mulai membaca MySQL | Koneksi kedua sudah bisa melihat catatan transfer sebelum pembacaan dimulai. |

## [test_transfer_runs.py](../../tests/monitoring/test_transfer_runs.py)

Memakai database uji

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `MON_001` | 1 | Program menghitung transaksi di MySQL | Jumlah baris dan total pinjaman tercatat di PostgreSQL. |
| `MON_002` | 1 | Program menambah dua catatan transfer | Setiap catatan mendapat kode unik yang berbeda. |
| `MON_003` | 1 | Program mencoba menyimpan batch_id kosong (NULL) | Database menolak catatan itu. |
| `MON_004` | 2 | Data kosong atau total berupa angka desimal besar | Tabel pemantauan menyimpan hasil sesuai masukan. |
| `MON_005` | 1 | Program hanya membaca ringkasan sumber | Status selesai tanpa membuat kelompok transfer. |
