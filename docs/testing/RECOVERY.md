# Melanjutkan pekerjaan setelah gangguan (RECOVERY)

[← Panduan utama](TEST_SCENARIOS.md)

Saat dimulai kembali, GMN memeriksa data yang sudah tersimpan. Program bisa menyambung kembali ke database (*reconnect*), mengulang pekerjaan (*retry*), atau berhenti jika hasil sebelumnya belum jelas.

## Data mana yang dipakai setelah mencoba lagi?

Contoh dari tes `CLN_001` pada tabel `trans_gadai`.

1. **Kondisi awal.** Program sudah menyimpan 20 baris di tabel sementara ketika pembacaan berikutnya gagal.
2. **Yang dilakukan tes.** Program mencoba lagi dari awal. Kali ini sumber tiruan berisi 43 baris.
3. **Hasil yang diharapkan.** Data akhir berjumlah 43 baris, terbagi menjadi 20 + 20 + 3. Tidak ada tambahan 20 baris dari percobaan pertama. Riwayat kedua percobaan tetap bisa ditelusuri.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k CLN_001 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/recovery/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_cleanup_retry.py](../../tests/recovery/test_cleanup_retry.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `CLN_001` | 1 | Transfer gagal lalu membaca ulang sumber yang kini berisi 43 baris | Hanya 43 baris baru yang tersedia di hasil akhir. Percobaan baru memiliki kode sendiri. |
| `CLN_002` | 8 | Identitas atau kondisi tabel sementara meragukan | Program tidak menghapus data yang belum terbukti aman untuk dibersihkan. |
| `CLN_003` | 2 | Dua transaksi saling menunggu hingga database menghentikan salah satunya | Program memeriksa apakah hasilnya sudah pasti sebelum membersihkan tabel kosong. |
| `CLN_004` | 2 | Proses berhenti setelah semua kelompok tersimpan | Program menyelesaikan tahap akhir tanpa membaca atau menyalin ulang data. |
| `CLN_005` | 1 | Tahap akhir berulang kali gagal | Memulai ulang program tidak menghapus batas percobaan. |
| `CLN_006` | 1 | Program telah menghabiskan batas percobaan transfer | Program berhenti sebelum membuka MySQL lagi. |
| `CLN_007` | 1 | MySQL menolak pengguna atau kata sandi | Program tidak mengulangi percobaan dengan pengaturan yang sama. |
| `CLN_008` | 1 | Jumlah atau total data tidak sesuai | Tabel sementara dipertahankan dan transfer berikutnya diblokir. |
| `CLN_009` | 1 | Program berhenti saat menunggu percobaan berikutnya (RETRY_WAIT) | Setelah dimulai ulang, program memakai catatan percobaan yang sudah disiapkan. |
| `CLN_010` | 1 | Proses kehilangan hak eksklusif atas transfer | Program berhenti mencoba ulang. |
| `CLN_011` | 2 | Jawaban database hilang saat tabel sementara dibersihkan | Program memeriksa perubahan yang sudah tersimpan sebelum melanjutkan. |
| `CLN_012` | 1 | Ada sisa data kemarin ketika transfer hari ini dimulai | Program menolak melanjutkan dan menjaga data kemarin. |
| `CLN_013` | 1 | Koneksi terputus lalu tersambung kembali | Program melanjutkan transfer yang sama tanpa membuat percobaan transfer baru. |
| `CLN_014` | 1 | Transfer berjalan normal | Program hanya membuka sumber sekali dan tidak menunggu percobaan ulang. |
| `CLN_015` | 1 | Proses sebelumnya berhenti saat kelompok kedua masih RUNNING | Program mencatat kegagalan kelompok lama lalu menghubungkan percobaan baru dengan riwayat sebelumnya. |

## [test_retry_policy.py](../../tests/recovery/test_retry_policy.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `RTY_001` | 1 | Pengguna mengatur kapan program boleh mencoba ulang | Program memakai pengaturan pengguna atau nilai bawaan. |
| `RTY_002` | 6 | Pilihan aktif, jeda, atau jumlah percobaan tidak valid | Program menolak pengaturan. |
| `RTY_003` | 12 | Kesalahan yang sama terjadi pada tahap berbeda | Program mempertimbangkan jenis kesalahan dan tahap yang sedang berjalan sebelum mencoba lagi. |
| `RTY_004` | 1 | Percobaan ulang memiliki jeda | Program menunggu sebelum memulai percobaan berikutnya. |

## [test_startup.py](../../tests/recovery/test_startup.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `RST_001` | 1 | Proses lain masih memegang kunci transfer | Program baru tidak memulai transfer. |
| `RST_002` | 1 | Program berhenti sebelum tabel sementara dibuat | Saat dijalankan lagi, program memeriksa catatan proses yang terputus. |
| `RST_003` | 4 | Koneksi berhenti sebelum atau setelah data disimpan | Baris yang sudah tersimpan tetap aman. Kelompok yang belum selesai ditandai gagal jika buktinya cukup. |
| `RST_004` | 10 | Riwayat tidak jelas atau tabel sementara masih perlu diperiksa | Program berhenti tanpa mengubah data. |
| `RST_005` | 2 | Data untuk tanggal itu sudah tersedia dan terverifikasi | Program tidak mengirim ulang, termasuk jika hasilnya kosong. |
| `RST_006` | 2 | Nama tabel sesuai tetapi tanggal atau hubungan dengan tabel utama salah | Program menolak melanjutkan. |
| `RST_007` | 1 | Ada catatan pembacaan sumber saja | Transfer baru tetap boleh berjalan. Pengiriman ganda diblokir sebelum membaca MySQL. |
| `RST_008` | 1 | Jawaban database hilang setelah menyimpan hasil pemulihan | Menjalankan program lagi tidak menulis ulang perubahan yang sama. |

## [test_startup_policy.py](../../tests/recovery/test_startup_policy.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `STA_001` | 6 | Nomor kelompok terlewat, jumlah baris salah, atau status tidak cocok | Program menolak riwayat yang tidak konsisten. |
| `STA_002` | 1 | Kelompok terakhir masih berjalan atau sudah selesai | Program menghitung baris yang sudah beres dan mengenali kelompok yang tersisa. |
| `STA_003` | 2 | Transfer dimulai lewat terminal atau fungsi Python | Program memeriksa kondisi sebelumnya sebelum membaca sumber. |

## Apa yang masih perlu diuji?

**REC-01 · P1 · Baru diuji sebagian**

Putuskan koneksi MySQL uji saat kelompok kedua dibaca. Ubah sumber lalu ulangi transfer. Pastikan hasil akhir hanya berisi data dari pembacaan baru.

**RST-01 · P1 · Baru diuji sebagian**

Hentikan program uji setelah satu kelompok disimpan dan, pada percobaan terpisah, saat tahap akhir. Jalankan kembali. Periksa kunci, status, dan pastikan data hanya muncul sekali.
