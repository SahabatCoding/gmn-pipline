# Pengaturan dan koneksi (CORE)

[← Panduan utama](TEST_SCENARIOS.md)

Sebelum memindahkan data, GMN membaca pengaturan dan membuka koneksi. PostgreSQL memberikan **kunci** (`lock`) kepada satu proses agar dua transfer tidak menulis bersamaan.

## Pengaturan mana yang dipakai?

Contoh dari tes `CFG_002` pada tabel `trans_gadai`.

1. **Kondisi awal.** Tes memasang `MYSQL_PORT=3307` untuk sementara. File `.env.example` juga berisi pengaturan port.
2. **Yang dilakukan tes.** Program membaca pengaturan MySQL dan PostgreSQL.
3. **Hasil yang diharapkan.** MySQL memakai 3307. Karena tes tidak mengatur `POSTGRES_PORT`, PostgreSQL memakai 5432 dari file contoh. Kamu tidak perlu mengubah `.env`.

## Coba sendiri

Contoh pertama bisa dijalankan tanpa database. Untuk menjalankan seluruh folder, siapkan database uji terlebih dahulu.

```powershell
# Jalankan contoh di atas
python -m pytest -k CFG_002 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/core/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_advisory_lock.py](../../tests/core/test_advisory_lock.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `LCK_001` | 2 | Dua transfer dimulai bersamaan | Meski tanggal berbeda, transfer kedua berhenti sebelum membuka MySQL. |
| `LCK_002` | 1 | Transaksi berhasil, dibatalkan, atau gagal | Proses pertama tetap memegang kunci sampai pekerjaannya selesai. |
| `LCK_003` | 1 | Koneksi pemegang kunci terputus | PostgreSQL melepaskan kunci agar proses lain bisa berjalan. |
| `LCK_004` | 5 | Transfer terhenti saat membaca, menyalin, memeriksa, atau memasang data | Kunci dilepas setelah penanganan gangguan selesai. |
| `LCK_005` | 1 | MySQL gagal terhubung | Proses lain bisa mengambil kunci. |
| `LCK_006` | 1 | Program hanya membaca ringkasan sumber (SOURCE_ONLY) | Pembacaan tetap boleh berjalan saat transfer aktif. |
| `LCK_007` | 1 | Tes memeriksa sisa data setelah transfer | Kunci baru dilepas setelah pemeriksaan selesai. |
| `LCK_008` | 1 | Pelepasan kunci juga gagal | Pesan kesalahan awal tetap terlihat. |
| `LCK_009` | 1 | Perintah SQL untuk meminta kunci gagal | Program melaporkan kesalahan SQL dan tidak menganggap kunci sedang dipakai. |

## [test_config.py](../../tests/core/test_config.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `CFG_001` | 2 | Program membaca pengaturan kedua database | Alamat, port, nama database, pengguna, dan kata sandi sesuai dengan yang dibutuhkan untuk membuka koneksi. |
| `CFG_002` | 1 | Tes mengatur MYSQL_PORT ke 3307 dan tidak mengatur POSTGRES_PORT | Program memakai 3307 untuk MySQL dan mengambil 5432 dari file contoh untuk PostgreSQL. |
| `CFG_003` | 3 | Kata sandi MySQL hilang atau hanya berisi spasi | Program menolak pengaturan itu. |
| `CFG_004` | 5 | Nomor port di luar rentang 1–65535 atau bukan bilangan bulat | Program menolak port tersebut. |
| `CFG_005` | 1 | Pengguna mengatur jumlah baris per kelompok | Program memakai ukuran yang dipilih atau nilai bawaan jika tidak diatur. |
| `CFG_006` | 7 | Ukuran kelompok kosong, nol, negatif, atau bukan bilangan bulat | Program menolak ukuran tersebut. |

## [test_connections.py](../../tests/core/test_connections.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `CON_001` | 4 | Kata sandi PostgreSQL diisi atau dikosongkan | Pengaturan koneksi menerima keduanya. Server tetap menentukan apakah pengguna boleh masuk. |
| `CON_002` | 4 | Pemeriksaan MySQL gagal | Program tetap memeriksa PostgreSQL dan tidak menampilkan kata sandi. |

## [test_logger.py](../../tests/core/test_logger.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `LOG_001` | 1 | Program berjalan dua kali | Catatan tiap proses disimpan terpisah. Kata sandi dan token akses disamarkan. |
| `LOG_002` | 1 | File catatan mencapai batas ukuran atau umur | Program membuat file baru dan hanya menghapus catatan yang sudah kedaluwarsa. |
| `LOG_003` | 1 | Program tidak bisa menulis file catatan | Terminal menampilkan satu peringatan. |
| `LOG_004` | 3 | Tingkat detail, ukuran file, atau lama penyimpanan tidak valid | Program menolak pengaturan. |

## [test_reconnect.py](../../tests/core/test_reconnect.py)

Memakai database uji · Prioritas tinggi

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `RCN_001` | 17 | Koneksi putus saat menulis atau menyimpan data | Program membuka koneksi baru dan memeriksa hasil sebelumnya. Jika hasilnya meragukan, proses berhenti. |
| `RCN_002` | 1 | Koneksi pertama dari terminal gagal sementara | Program mencoba lagi dan melepas kunci setelah selesai. |

## [test_reconnect_policy.py](../../tests/core/test_reconnect_policy.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `RCP_001` | 1 | Batas waktu, jeda, dan jumlah percobaan diatur | Program memakai nilai yang diberikan atau nilai bawaan. |
| `RCP_002` | 6 | Pengaturan untuk menyambung kembali tidak valid | Program menolak pengaturan. |
| `RCP_003` | 12 | Database sementara tidak tersedia, kata sandi salah, atau perintah SQL keliru | Program membedakan gangguan sementara dari kesalahan yang perlu diperbaiki. |
| `RCP_004` | 1 | Koneksi tidak bisa dipakai lagi | Program mengenali koneksi yang rusak. |
| `RCP_005` | 1 | Koneksi terbuka tetapi gagal saat diperiksa | Percobaan itu tetap dihitung dalam batas percobaan. |
| `RCP_006` | 2 | Kata sandi atau penulisan SQL salah | Program berhenti mencoba kembali. |

## Apa yang masih perlu diuji?

**LCK-01 · P1 · Baru diuji sebagian**

Saat pemeriksaan berlangsung, coba ubah tabel sementara dari koneksi kedua. Perubahan harus menunggu sampai pemeriksaan dan penyimpanan selesai.

**CON-01 · P1 · Belum ada tes langsung**

Berikan nama database selain datamart_dev. Gunakan koneksi tiruan untuk memastikan program menolak nama itu sebelum mencoba terhubung.
