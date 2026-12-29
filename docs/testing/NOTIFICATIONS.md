# Mengirim kabar tentang hasil transfer (NOTIFICATIONS)

[← Panduan utama](TEST_SCENARIOS.md)

Tes memakai pengirim tiruan (*mock*) untuk menghitung berapa kali program mencoba mengirim pesan. **Antrean** menyimpan pesan yang masih menunggu penanganan. Tes ini tidak mengirim email atau Telegram ke penerima asli.

## Apakah penerima mendapat dua pesan saat database pulih?

Contoh dari tes `EVT_002` pada tabel `trans_gadai`.

1. **Kondisi awal.** PostgreSQL dibuat seolah tidak tersedia. Program menghubungi pengirim tiruan dan menyimpan catatan di komputer lokal.
2. **Yang dilakukan tes.** Setelah database tersedia, tes menyalin catatan lokal ke database dua kali.
3. **Hasil yang diharapkan.** Hanya satu catatan `DATABASE_UNAVAILABLE` berstatus `SENT` yang tersimpan. Pengirim tiruan hanya dipanggil sekali.

## Coba sendiri

Gunakan [database khusus pengujian](TEST_SCENARIOS.md#database-uji) untuk kedua perintah berikut.

```powershell
# Jalankan contoh di atas
python -m pytest -k EVT_002 -v

# Jalankan semua tes di bagian ini
python -m pytest tests/notifications/ -v
```

Klik nama file untuk membuka kode. Kolom **Kasus** menunjukkan berapa kali tes dijalankan dengan masukan atau kondisi yang berbeda.

## [test_cli.py](../../tests/notifications/test_cli.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `CLI_001` | 2 | Pengguna memilih Telegram atau email | Hanya kanal yang dipilih menerima satu panggilan kirim tiruan. |
| `CLI_002` | 1 | Pengguna memilih pratinjau, mematikan notifikasi, atau belum melengkapi pengaturan | Program tidak mencoba mengirim pesan. |
| `CLI_003` | 1 | Waktu tunggu pengiriman habis | Program melaporkan kegagalan tanpa menampilkan token. |
| `CLI_004` | 1 | Pengguna mencoba contoh pesan kegagalan | Pesan menyebutkan bahwa ini tes, menunjukkan kemajuan, dan menjelaskan penerima tidak perlu bertindak. |

## [test_dispatcher.py](../../tests/notifications/test_dispatcher.py)

Memakai database uji

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `EVT_001` | 5 | Transfer sukses, pulih, kehabisan percobaan, gagal validasi, atau gagal mengirim kabar | Riwayat sesuai kejadian. Kegagalan mengirim kabar tidak mengubah transfer yang sudah sukses. |
| `EVT_002` | 1 | Database kembali aktif dan catatan lokal dikirim ulang | Program menyimpan satu catatan tanpa mengirim pesan dua kali. |

## [test_notification.py](../../tests/notifications/test_notification.py)

Tanpa server database

| ID | Kasus | Apa yang terjadi? | Hasil yang diharapkan |
|---|---:|---|---|
| `NTF_001` | 1 | Notifikasi dimatikan atau pengaturan kanal salah | Program membedakan fitur yang dimatikan dari pengaturan yang tidak valid. |
| `NTF_002` | 1 | Transfer berhasil langsung atau setelah sempat gagal | Program memilih jenis pesan sesuai kejadian dan pengaturan. |
| `NTF_003` | 2 | Telegram atau email gagal beberapa kali | Program berhenti pada batas percobaan dan bisa melanjutkan antrean setelah dimulai ulang. |
| `NTF_004` | 1 | Beberapa pekerja ingin mengirim pesan yang sama | Program membatasi pengiriman bersamaan dan menghormati jeda antarpercobaan. |
| `NTF_005` | 1 | Proses berhenti saat hasil pengiriman belum diketahui | Pesan tetap ditandai sedang ditangani agar tidak langsung dikirim dua kali. |
| `NTF_006` | 1 | Tes meniru sambungan email dan Telegram | Email memulai koneksi terenkripsi sebelum masuk. Telegram memakai HTTPS. |
| `NTF_007` | 1 | Dua proses mengambil satu pesan dari antrean | Hanya satu proses mendapat hak mengirimnya. |

## Apa yang masih perlu diuji?

**NTF-01 · P2 · Baru diuji sebagian**

Jika perlu menguji pengiriman sungguhan, gunakan alamat atau grup khusus uji. Pastikan penerima mendapat tepat satu pesan tanpa informasi sensitif.

**Hasil terbaru NTF-01.** [E2E_002](E2E.md#e2e_002--telegram-setelah-tiga-percobaan-ulang-gagal) sudah memeriksa satu pengiriman Telegram asli setelah tiga retry gagal. API Telegram mengonfirmasi pesan diterima. Tampilan di perangkat penerima dan pengiriman email asli belum diperiksa.
