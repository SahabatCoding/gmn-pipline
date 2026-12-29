# Pemeriksaan koneksi MySQL dan PostgreSQL

Gunakan Python untuk memeriksa akses ke MySQL (sumber) dan PostgreSQL (tujuan). Perintah ini menjalankan `SELECT 1` di setiap database lalu menutup koneksi.

## Instalasi

Jalankan dari folder proyek di PowerShell. Proyek ini diuji dengan Python 3.14.

```powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

## Konfigurasi lokal

Siapkan dua server aktif dan akun yang dapat mengakses database yang dituju. Isi `.env` dengan pengaturan berikut.

| MySQL | PostgreSQL | Nilai |
| --- | --- | --- |
| MYSQL_HOST | POSTGRES_HOST | Alamat server, misalnya `127.0.0.1` |
| MYSQL_PORT | POSTGRES_PORT | Port server, biasanya 3306 dan 5432 |
| MYSQL_DATABASE | POSTGRES_DATABASE | Nama database yang sudah tersedia |
| MYSQL_USER | POSTGRES_USER | Nama pengguna |
| MYSQL_PASSWORD | POSTGRES_PASSWORD | Kata sandi akun |

Jika PostgreSQL mengizinkan koneksi tanpa kata sandi, biarkan `POSTGRES_PASSWORD=` kosong atau hapus baris tersebut. Jika server meminta kata sandi, isi `POSTGRES_PASSWORD`. Semua pengaturan lainnya wajib diisi.

Variabel lingkungan sistem mengungguli nilai di `.env`, termasuk jika nilainya kosong. Simpan kredensial hanya di lingkungan lokal. Git mengabaikan `.env`.

## Pengujian

Lihat [indeks skenario per komponen](docs/testing/TEST_SCENARIOS.md) untuk memilih ID, marker, dan database uji. Perintah tanpa filter menjalankan integrasi juga. Gunakan server uji terpisah.

Jalankan `python -m pytest -q -m unit` untuk menguji konfigurasi, koneksi, dan pemrosesan batch tanpa server database.

Jalankan `python check_connections.py` untuk memeriksa kedua server dengan batas waktu koneksi lima detik per server. Kode keluar 0 berarti keduanya berhasil.

```text
MySQL: OK
PostgreSQL: OK
```

Jika salah satu gagal, perintah tetap memeriksa server lainnya dan mengembalikan kode keluar 1. Contoh hasil jika `MYSQL_PORT` diisi 0 saat PostgreSQL tersedia:

```text
MySQL: GAGAL - MYSQL_PORT harus berupa angka 1-65535
PostgreSQL: OK
```

Jika koneksi gagal, periksa status server, alamat, port, nama database, dan kredensial untuk database yang dilaporkan.

## Hasil uji tahap 2

Pengujian lokal menggunakan server sementara MySQL 8.0 dan PostgreSQL 18.

| Skenario | MySQL | PostgreSQL | Kode keluar |
| --- | --- | --- | --- |
| Konfigurasi valid | OK | OK | 0 |
| Port MySQL 0 | Gagal validasi | OK | 1 |
| Kata sandi MySQL salah | Gagal terhubung | OK | 1 |
| Kata sandi PostgreSQL salah | OK | Gagal terhubung | 1 |

## Tahap 3 — Monitoring agregat MySQL

Atur `MYSQL_DATABASE` di `.env` ke database yang berisi tabel `trans_gadai` dan `POSTGRES_DATABASE=datamart_dev`. Jalankan [sql/schema.sql](sql/schema.sql) di `datamart_dev` untuk menyiapkan tabel `etl_monitoring.monitoring`.

Jalankan `python -m pytest -v` dengan kedua server aktif. Tes integrasi membaca agregat dari MySQL, memeriksa hasil insert di PostgreSQL, lalu menjalankan `ROLLBACK` dan memastikan ID uji sudah tidak ditemukan. Nomor urut ID dapat melompat setelah pengujian.

Untuk menyimpan satu baris secara permanen, jalankan `python monitoring.py`. Kolom `source_count` berisi `COUNT(*)` dan `source_sum` berisi `SUM(nilaiPinjaman)`. Eksekusi mandiri memakai `run_type=SOURCE_ONLY`. Catatan berstatus `RUNNING` sebelum agregasi, lalu `SUCCESS` atau `FAILED`. Eksekusi ini tidak membuat batch atau partisi.

Jalankan kembali `sql/schema.sql` pada database lama untuk menambahkan kolom monitoring. Nilai historis yang belum pernah diukur tetap `NULL`. Dua tes skema membuat database PostgreSQL sementara dengan nama acak lalu menghapusnya setelah tes. Jika pengguna tidak memiliki hak `CREATEDB`, pytest melewati kedua tes tersebut.

## Tahap 4 - Advisory Lock transfer

Setiap transfer `trans_gadai` mencoba mengambil advisory lock PostgreSQL tingkat sesi dengan ID `1001` sebelum membuka MySQL. Semua tanggal memakai lock yang sama karena menggunakan satu tabel staging. Jalankan transfer melalui `staging.py`. Monitoring mandiri `monitoring.py` tetap dapat berjalan bersamaan.

| Kode keluar | Hasil |
| --- | --- |
| 0 | Transfer berhasil atau partisi tanggal tersebut sudah selesai dan terverifikasi |
| 1 | Startup memblokir transfer, terjadi kesalahan teknis, atau validasi berbeda |
| 2 | Transfer lain memegang lock. Proses langsung berhenti tanpa membuka MySQL atau menulis data. |

Lock tetap dipegang selama transaksi batch dan dilepaskan pada sesi yang sama setelah status akhir dicatat. Saat tes transfer langsung, lock juga melindungi rollback dan pemeriksaan sisa data. Laporan mencatat hasil pelepasannya.

Jalankan `python -m pytest -v tests/core/test_advisory_lock.py` untuk menguji dua sesi pada database sementara. Tes ini memerlukan hak `CREATEDB` dan akan dilewati jika hak tersebut tidak tersedia.

## Transfer harian ke partisi PostgreSQL

Jalankan [sql/schema.sql](sql/schema.sql) di `datamart_dev` untuk menyiapkan tabel induk sebelum transfer atau tes integrasi. Jalankan perintah berikut satu kali untuk tanggal data yang diinginkan.

```powershell
python staging.py --as-of-date 2026-12-24
```

Tanggal tersebut menjadi label seluruh isi `trans_gadai` dari satu snapshot MySQL. Setiap transfer membuat satu baris monitoring. Semua batch memakai UUID yang sama untuk data staging dan `monitoring.id` sebagai `monitoring_id` di `etl_monitoring.batch_runs`.

Atur jumlah maksimum baris per batch di `.env`, misalnya `BATCH_SIZE=1000`. Nilainya harus berupa bilangan bulat positif. Jika pengaturan ini tidak ada, transfer memakai 20 baris per batch. Perubahan berlaku saat perintah berikutnya dijalankan. Batch terakhir dapat berisi lebih sedikit baris.

### Tahap 5 - Transaksi atomik per batch

Python menyimpan `RUNNING` sebelum extract. Dalam satu transaksi PostgreSQL, Python melakukan COPY ke staging dan memperbarui tepat satu batch menjadi `SUCCESS` beserta jumlah baris aktual dan metrik extract serta load. Progres baru bertambah setelah COMMIT atau pelepasan SAVEPOINT pada tes. Nomor batch dimulai dari 1. Jumlah batch mengikuti `COUNT(*)` agar baris dengan `noSbg` kosong tetap terbaca.

Jika transaksi dibatalkan, data batch dan pembaruan SUCCESS ikut dibatalkan. Setelah rollback terkonfirmasi, aplikasi mencatat FAILED dengan nol baris. Jika hasil COMMIT atau rollback tidak dapat dipastikan, transfer berhenti tanpa memaksakan status batch. Batch sebelumnya tetap tersimpan.

Durasi transaksi, durasi keseluruhan batch, RSS akhir dan waktu selesai diisi setelah COMMIT. Kegagalan pembaruan ini menghasilkan peringatan. Kolom yang belum terisi dapat bernilai NULL meskipun batch sudah SUCCESS.

Jalankan `python -m pytest -v tests/load/test_atomic_batch.py` untuk menguji visibilitas COMMIT dari dua sesi PostgreSQL pada database sementara (memerlukan hak `CREATEDB`). Laporan `report/*_atomic_batch.md` membandingkan jumlah baris staging untuk UUID transfer dengan total baris batch SUCCESS untuk monitoring yang sama. Tes transfer langsung menyertakan perbandingan tersebut sebelum pemasangan partisi.

### Membaca hasil transfer

Untuk `run_type=TRANSFER`, lihat `current_stage` dan `updated_at` di monitoring untuk mengetahui tahap terakhir. Status `SUCCESS` diberikan setelah validasi cocok dan partisi berhasil dipasang. Jika gagal, periksa `error_message`, `validation_status`, dan `partition_status`. Nilai hasil yang masih `NULL` berarti tahap tersebut belum dijalankan atau tidak berlaku.

Durasi batch mencakup seluruh waktu dari awal pembacaan sampai transaksi batch selesai. Metrik extract mencakup SELECT detail pada batch pertama. Durasi COPY dan penyelesaian transaksi diukur terpisah. Kolom RAM menunjukkan RSS sesaat dalam MiB setelah extract, setelah COPY, dan di akhir batch. Durasi transfer juga mencakup agregasi, penyiapan staging, validasi, dan pemasangan partisi.

Saat transfer normal, sesi PostgreSQL lain dapat membaca progres yang sudah tersimpan. Saat pengujian dengan transaksi luar, gunakan log terminal dan laporan karena perubahan di dalam savepoint belum terlihat dari sesi lain.

```sql
SELECT m.id, m.as_of_date, m.status, m.current_stage, m.total_batches,
       COUNT(*) FILTER (WHERE b.status = 'SUCCESS') AS batch_selesai,
       COALESCE(SUM(b.row_count) FILTER (WHERE b.status = 'SUCCESS'), 0) AS baris_selesai,
       ROUND(100.0 * COALESCE(SUM(b.row_count) FILTER (WHERE b.status = 'SUCCESS'), 0)
             / NULLIF(m.source_count, 0), 2) AS persen
FROM etl_monitoring.monitoring m
LEFT JOIN etl_monitoring.batch_runs b ON b.monitoring_id = m.id
WHERE m.run_type = 'TRANSFER'
GROUP BY m.id
ORDER BY m.id DESC LIMIT 10;
```

### Tahap 6 - Finalisasi atomik

Setelah seluruh batch selesai, PostgreSQL memeriksa nomor batch, status SUCCESS, dan jumlah baris untuk satu transfer. Staging dikunci selama pemeriksaan dan pemasangan partisi. Satu query memeriksa seluruh staging untuk membandingkan COUNT dan SUM dengan sumber serta mendeteksi UUID dan tanggal yang salah.

- Jika pemeriksaan lolos, ATTACH, perubahan nama menjadi `bronze_promas.trans_gadai_YYYYMMDD`, dan pembaruan monitoring SUCCESS terjadi dalam satu transaksi. Sumber kosong menghasilkan partisi kosong tanpa batch.
- Jika validasi berbeda, status FAILED dan bukti yang tersedia disimpan tanpa memasang partisi. Periksa `current_stage` dan `error_message` untuk UUID transfer tersebut.
- Jika pemasangan atau pembaruan akhir gagal, rollback membatalkan perubahan partisi. Batch yang telah berhasil tetap ada di staging. Aplikasi mencatat kegagalan setelah rollback terkonfirmasi.
- Jika hasil transaksi belum diketahui, aplikasi berhenti tanpa menulis ulang status akhir. Kegagalan memperbarui durasi sesudah COMMIT hanya menghasilkan peringatan.

Jalankan `python -m pytest -v tests/pipelines/test_atomic_finalization.py` untuk mengamati publikasi dari dua sesi PostgreSQL. Tes memakai database sementara dan memerlukan hak `CREATEDB`. Hasil tersedia di `report/*_atomic_finalization.md`.

Untuk menjalankan tes integrasi, pastikan staging tersedia untuk dibuat dan tanggal hari ini serta 30–31 Desember 2099 belum digunakan. Jalankan `python -m pytest -v`. Tes menggunakan savepoint dan rollback untuk membersihkan data dan partisi uji. Perintah `python -m pytest -v tests/e2e/test_transfer_database.py` menghasilkan laporan satu transfer langsung di `report/`, termasuk baris aktual `batch_runs` sebelum rollback dan hasil pemeriksaan setelahnya.

### Tahap 7 - Reconnect PostgreSQL

Saat menjalankan `staging.py`, Python membuka sesi PostgreSQL pengganti jika jaringan terputus atau server sementara tidak tersedia. Pengaturan berikut opsional di `.env`.

| Variabel | Bawaan | Arti |
| --- | ---: | --- |
| POSTGRES_CONNECT_TIMEOUT | 5 | Batas waktu membuka koneksi dalam detik, bilangan bulat positif |
| POSTGRES_RECONNECT_MAX_ATTEMPTS | 5 | Jumlah maksimum percobaan baru per gangguan, bilangan bulat positif |
| POSTGRES_RECONNECT_INTERVAL_SECONDS | 5 | Jeda dalam detik antarpercobaan, bilangan bulat mulai dari nol |

Percobaan pengganti pertama langsung berjalan. Kegagalan pemeriksaan koneksi ikut mengurangi jatah percobaan. Kesalahan autentikasi, konfigurasi, izin, dan SQL langsung menghentikan operasi yang gagal.

Setiap sesi memeriksa `datamart_dev` dan mengambil advisory lock `1001` sebelum memeriksa data. Jika lock sibuk, CLI keluar dengan kode 2. Log terminal menunjukkan tahap, percobaan, dan keputusan setelah pemeriksaan.

- Batch SUCCESS dengan identitas dan baris yang cocok dilanjutkan tanpa COPY kedua. Metrik tambahan dapat kosong jika koneksi putus sesudah COMMIT.
- Batch RUNNING hanya dikirim ulang sekali jika transaksi lama sudah batal, staging konsisten, dan seluruh baris masih tersedia di RAM. Cursor MySQL tetap sama.
- Partisi yang sudah terpasang dan terkonfirmasi SUCCESS dipertahankan. Jika finalisasi batal dan staging lengkap, validasi serta finalisasi diulang maksimal sekali.
- Jika bukti bertentangan, snapshot MySQL hilang, atau batas percobaan tercapai, transfer berhenti. Periksa log dan monitoring sebelum mengambil tindakan. Staging tidak dihapus otomatis.

Pemulihan hanya berlaku dalam proses Python yang sama. Pemanggil yang meminjamkan koneksi PostgreSQL langsung, termasuk tes dengan transaksi luar, tetap mengendalikan sesi dan rollback sendiri.

Jalankan `python -m pytest -v tests/core/test_reconnect.py` dengan akun PostgreSQL uji yang memiliki hak `CREATEDB`. Tes memakai cursor sumber simulasi dan sesi PostgreSQL nyata di database sementara. Laporan tersimpan di `report/*_reconnect.md`. Gunakan konfigurasi database uji untuk menjalankan seluruh suite dengan `python -m pytest -v`.

### Tahap 8 - Startup Recovery

Setiap kali `staging.py` dijalankan, Python memeriksa PostgreSQL setelah memperoleh lock 1001 dan sebelum membuka MySQL. Karena semua tanggal memakai staging yang sama, pemeriksaan mencakup transfer RUNNING dari tanggal lain. Monitoring mandiri SOURCE_ONLY diabaikan. Tabel berikut menjelaskan perilaku ketika retry otomatis dinonaktifkan.

| Kondisi | Keputusan |
| --- | --- |
| Tidak ada pekerjaan tertinggal dan tanggal tujuan masih tersedia | Mulai transfer baru. |
| Transfer lama terbukti terputus | Tandai monitoring dan batch RUNNING yang terkonfirmasi batal sebagai FAILED dalam satu transaksi, lalu berhenti. Cari tahap STARTUP_RECOVERY di monitoring. |
| Seluruh batch berhasil dan agregat staging cocok | Laporkan siap finalisasi dan berhenti. Staging tetap utuh. |
| Partisi tujuan dan hasil transfer sudah terverifikasi | Laporkan sudah selesai tanpa membaca ulang MySQL. |
| Bukti tidak konsisten atau pemilik staging tidak dapat dipastikan | Hentikan proses tanpa mengubah status. Staging kosong juga memblokir transfer baru. |

Recovery mempertahankan batch SUCCESS dan tidak menjalankan ulang COPY atau memasang partisi. Jika koneksi putus saat COMMIT recovery, proses berhenti. Startup berikutnya memeriksa ulang data PostgreSQL.

Untuk menguji restart, gunakan PostgreSQL uji dengan hak `CREATEDB` dan jalankan `python -m pytest -v tests/recovery/test_startup_policy.py tests/recovery/test_startup.py`. Tes menutup sesi sumber gangguan di database sementara dan memeriksa hasilnya dari sesi lain.

### Tahap 9 - Cleanup dan Retry

Sebelum menjalankan versi ini pada database lama, jalankan kembali [sql/schema.sql](sql/schema.sql) di `datamart_dev`. Skrip menambahkan kolom riwayat retry dan indeks unik agar setiap transfer hanya memiliki satu pengganti langsung. Identitas staging lama tidak diisi otomatis.

`staging.py` mencatat monitoring sebelum membuka MySQL. Jika terjadi gangguan sementara, aplikasi memeriksa hasil transaksi terlebih dahulu. Reconnect PostgreSQL tahap 7 tetap mendapat kesempatan menyelesaikan batch di sesi pengganti.

| Variabel opsional di `.env` | Bawaan | Arti |
| --- | --- | --- |
| `ETL_RETRY_ENABLED` | `true` | Pilih `false` untuk menghentikan cleanup dan retry otomatis. Pemeriksaan startup tetap berjalan. |
| `ETL_RETRY_MAX_ATTEMPTS` | `3` | Bilangan bulat positif. Satu transfer awal memiliki maksimal tiga retry penuh secara bawaan. Retry finalisasi memiliki penghitung terpisah dengan batas yang sama. |
| `ETL_RETRY_INTERVAL_SECONDS` | `60` | Jeda dalam detik sebelum setiap retry. Gunakan bilangan bulat minimal nol. |

**Retry penuh** berlaku saat snapshot sumber hilang atau transaksi parsial gagal sementara. Aplikasi memeriksa status FAILED, lock, tanggal, OID tabel, UUID, dan jumlah baris yang sudah berhasil. Staging kosong memerlukan bukti kepemilikan saat pembuatan dan nol baris SUCCESS. Jika aman, aplikasi menghapus tabel staging dan mencatat cleanup serta reservasi pengganti dalam satu transaksi. Jika staging belum pernah dibuat, tidak ada tabel yang dihapus.

Transfer pengganti menggunakan UUID, monitoring, dan snapshot MySQL baru. `retry_of_id` menunjuk percobaan sebelumnya. Pemeriksaan COUNT dan SUM menggunakan snapshot baru karena `--as-of-date` menentukan tanggal partisi dan query tetap membaca seluruh tabel sumber. Pemanggil yang hanya meminjamkan cursor lewat `transfer()` tidak menjalankan retry penuh.

**Retry finalisasi** berlaku jika seluruh batch SUCCESS, staging dan agregat sesuai dengan monitoring, serta partisi belum terpasang. Aplikasi menjalankan kembali validasi dan publikasi atomik dengan monitoring yang sama tanpa membuka MySQL, menghapus staging, atau mengulang COPY.

**Setelah restart**, jalankan kembali perintah yang sama untuk tanggal transfer tersebut. Aplikasi membaca reservasi `RETRY_WAIT` atau `FINALIZATION_WAIT` dari PostgreSQL dan memeriksa ulang lock serta data setelah jeda. Restart tidak menghapus hitungan retry. Jika batas tercapai, kepemilikan meragukan, hasil transaksi belum terkonfirmasi, atau validasi gagal, periksa riwayat sebelum mengambil tindakan. Kesalahan izin, autentikasi, sintaks, dan constraint tidak memicu retry otomatis.

```sql
SELECT id, batch_id, as_of_date, status, current_stage, retry_of_id, retry_count,
       finalization_retry_count, retry_type, retryable, cleanup_status, cleanup_at,
       staging_oid, error_message
FROM etl_monitoring.monitoring
WHERE run_type = 'TRANSFER' AND destination_table = 'bronze_promas.trans_gadai'
ORDER BY id DESC LIMIT 20;
```

Jalankan tes berikut pada database uji dengan hak `CREATEDB`. Tes integrasi memakai tabel dan sesi PostgreSQL sementara dengan COMMIT nyata.

```powershell
python -m pytest -v tests/recovery/test_retry_policy.py tests/recovery/test_cleanup_retry.py
```

### Tahap 10 - Logging permanen dan alarm PIC

Jalankan kembali [sql/schema.sql](sql/schema.sql) di `datamart_dev` untuk menambahkan `etl_monitoring.notification_logs`. Salin pengaturan yang diperlukan dari [.env.example](.env.example) ke `.env` lokal. Notifikasi nonaktif secara bawaan. Logging terminal dan file tetap berjalan.

#### Menelusuri eksekusi

Setiap pemanggilan `staging.py` memiliki satu `execution_id` sejak sebelum koneksi pertama. Gunakan ID tersebut untuk mencari seluruh rangkaian percobaan. UUID transfer dapat berubah saat retry penuh. Setiap proses menggunakan nama file berisi jenis log, tanggal, ID eksekusi tanpa tanda hubung, dan nomor urut.

| Lokasi bawaan | Isi | Retensi |
| --- | --- | --- |
| `logs/pipeline/` | Tahap ETL, progres, RAM, durasi, dan hasil akhir | 30 hari |
| `logs/error/` | ERROR dan CRITICAL | 90 hari |
| `logs/notification/` | Keputusan alarm, pengiriman, dan sinkronisasi | 90 hari |

Atur `APP_ENV` sesuai lingkungan dan `LOG_DIRECTORY` ke direktori yang dapat ditulis. Gunakan direktori kerja yang konsisten untuk jalur relatif. `LOG_LEVEL` menerima DEBUG, INFO, WARNING, ERROR, atau CRITICAL. Nilai awal INFO. File UTF-8 berganti saat hari berubah atau akan melewati `LOG_MAX_SIZE_MB` (50 MB). Saat membuka file baru, aplikasi memeriksa usia arsip jenis tersebut berdasarkan tanggal nama file. Atur `LOG_RETENTION_DAYS`, `ERROR_LOG_RETENTION_DAYS`, dan `NOTIFICATION_LOG_RETENTION_DAYS` dalam hari. Jika penulisan gagal, periksa peringatan terminal dan ruang disk.

#### Mengaktifkan satu kanal

1. Pilih `NOTIFICATION_CHANNEL=TELEGRAM` dan isi `TELEGRAM_BOT_TOKEN` serta `TELEGRAM_CHAT_ID`. Untuk email pilih `NOTIFICATION_CHANNEL=EMAIL`, lalu isi `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, dan `SMTP_TO`. Server SMTP harus mendukung STARTTLS.
2. Pastikan penerima dan lingkungan sesuai. Aktifkan `NOTIFICATION_ENABLED=true` hanya jika pengiriman sungguhan diizinkan. Simpan rahasia di lingkungan lokal. Batasi akses ke file log dan antrean.
3. `NOTIFY_ON_SUCCESS=false` menonaktifkan pesan sukses rutin. `NOTIFY_ON_RECOVERY=true` mengirim satu pemberitahuan ketika proses pulih. Lock sibuk dan partisi yang sudah selesai tidak menghasilkan alarm baru.

Alarm kegagalan mengikuti keputusan akhir ETL setelah sesi transfer ditutup. Gangguan yang masih dalam proses retry cukup dicatat. Kegagalan pengiriman tidak mengubah kode keluar, status ETL, atau jumlah transfer. Pesan tidak menyertakan nominal pinjaman. Proses yang mati mendadak hanya dapat melaporkan temuan ketika aplikasi berjalan kembali.

#### Antrean dan riwayat

Antrean SQLite berada di `data/notification_queue/queue.sqlite3` relatif terhadap akar proyek. Proses yang berbagi file ini menggunakan klaim atomik. Jalankan instans untuk lingkungan dan penerima yang sama pada penyimpanan yang sama. Antrean lokal tidak mengoordinasikan server berbeda. PostgreSQL boleh tidak tersedia saat alarm dikirim.

Nilai bawaan `NOTIFICATION_TIMEOUT_SECONDS=10` mengatur timeout operasi jaringan. `NOTIFICATION_MAX_ATTEMPTS=3` mencakup kiriman pertama per putaran. `NOTIFICATION_COOLDOWN_MINUTES=60` membatasi pengulangan insiden yang sama. Saat notifikasi dinonaktifkan, antrean lama tidak dikirim. Saat aktif, aplikasi memeriksa antrean setelah ETL berakhir.

| Status | Makna |
| --- | --- |
| PENDING | Menunggu pengiriman atau belum ada konfirmasi kanal. |
| SENT | Kanal mengonfirmasi penerimaan. Jika sinkronisasi gagal, hanya riwayat yang dikirim ulang ke PostgreSQL. |
| FAILED | Seluruh percobaan putaran ini gagal. Pekerjaan yang belum terselesaikan dapat dicoba lagi pada eksekusi berikutnya. |

Periksa antrean lokal dari folder proyek dengan perintah baca berikut.

```powershell
python -c "import sqlite3; db=sqlite3.connect('file:data/notification_queue/queue.sqlite3?mode=ro', uri=True); print(db.execute('SELECT delivery_id, event_type, status, attempt_count, claimed, resolved, dirty FROM deliveries ORDER BY created_at DESC LIMIT 20').fetchall())"
```

`dirty=1` berarti riwayat menunggu sinkronisasi. `resolved=1` menandai insiden yang sudah pulih. Jika proses mati ketika `claimed=1`, periksa penerimaan di kanal PIC dan log sebelum tindakan manual. Aplikasi tidak mengambil ulang klaim tersebut secara otomatis. Timeout setelah kanal menerima pesan bisa menyebabkan kiriman ganda saat percobaan berikutnya. Telegram dan SMTP tidak memberi jaminan pengiriman tepat satu kali.

```sql
SELECT delivery_id, execution_id, monitoring_id, channel, event_type, status,
       attempt_count, error_message, sent_at, created_at
FROM etl_monitoring.notification_logs
ORDER BY created_at DESC LIMIT 20;
```

#### Pengujian

Lihat [indeks skenario per komponen](docs/testing/TEST_SCENARIOS.md) untuk memilih ID, marker, dan database uji. Perintah tanpa filter menjalankan integrasi juga. Gunakan server uji terpisah.

Gunakan database uji dengan hak `CREATEDB`. Tes mengisolasi direktori log dan antrean, serta menggunakan simulasi Telegram dan SMTP.

```powershell
python -m pytest -v tests/core/test_logger.py tests/notifications/test_notification.py
python -m pytest -v tests/notifications/test_dispatcher.py
python -m pytest -v
```
