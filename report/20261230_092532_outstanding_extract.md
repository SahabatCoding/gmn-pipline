# Tahap 13 · Pengujian ulang MySQL lokal

30 Desember 2026 · MySQL 8.0.46 · Tanggal posisi 27 Desember 2026

[Hasil per kasus dan per batch](20261230_092532_518563_pytest.md) · **40 lulus, 0 gagal, 0 error, 0 dilewati** dalam 21,81 detik. Terdapat 26 kasus unit dan 14 integrasi. Koleksi seluruh proyek berjumlah 304 kasus. Sesi ini hanya menjalankan file tahap 13.

```powershell
python -m pytest -q --tb=short -p no:cacheprovider -o log_cli=false tests/extract/test_outstanding_gadai.py
```

Parameter TEST_MYSQL_* dipasang khusus di proses tes setelah memeriksa bahwa host adalah loopback. Fixture mengeluarkan ONLY_FULL_GROUP_BY dari mode sesi pembaca saja. OSX_019 memastikan sesi kontrol dan sesi baru tetap memakai mode awal. Mode global sebelum dan sesudah sama, termasuk ONLY_FULL_GROUP_BY. Hash SHA-256 kedua file SQL MySQL tidak berubah. Pengujian ini tidak menetapkan mode produksi atau menghilangkan ambiguitas GROUP BY.

## Bukti extract

Ketiga kasus menggunakan data sintetis identik. COUNT kontrol, sumber dan detail sama-sama 10.000. SUM pokokAwal pada ketiganya 50.005.000. Selisih COUNT dan SUM nol untuk setiap ukuran batch.

| Ukuran | Batch | Agregasi (s) | SELECT (s) | Baris pertama (s) | Total (s) | Baris/s | RSS maks (MB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1.000 | 10 | 0,653859 | 0,433159 | 0,433518 | 1,282475 | 7.797,4 | 70,44 |
| 5.000 | 2 | 0,635594 | 0,430429 | 0,430785 | 1,275363 | 7.840,9 | 73,79 |
| 10.000 | 1 | 0,629775 | 0,446987 | 0,447345 | 1,318511 | 7.584,3 | 77,32 |

RSS adalah sampel memori seluruh proses Python. Waktu baris pertama sudah mencakup SELECT. Satu eksekusi lokal per ukuran belum cukup untuk menentukan ukuran optimal di produksi. Snapshot awal tetap melihat 3.500 dan snapshot baru melihat 4.500 setelah COMMIT dari koneksi kedua. Uji tanggal, NULL, JOIN, urutan 78 kolom dan batch terakhir juga lulus.

Semua 14 fixture memverifikasi cleanup, termasuk simulasi kegagalan. Katalog MySQL menunjukkan 0 database gmn_test_ sebelum dan setelah sesi. Tidak ada akses ke MySQL perusahaan atau PostgreSQL.
