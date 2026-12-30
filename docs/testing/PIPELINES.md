# Menjalankan tahapan transfer (PIPELINES)

[← Panduan utama](TEST_SCENARIOS.md)

*Pipeline* adalah urutan pekerjaan dari membaca sumber sampai menyediakan data untuk pengguna. GMN menyimpan perubahan dengan `COMMIT`. Jika terjadi kesalahan sebelum penyimpanan selesai, `ROLLBACK` membatalkan perubahan dalam transaksi itu.

## Transfer outstanding tahap 14

[Pengatur transfer](../../etl/pipelines/outstanding_gadai.py) menerima dua fungsi pembuka koneksi, satu UUID transfer, ukuran batch dan tanggal posisi. Sediakan koneksi baru untuk setiap pemanggilan. PostgreSQL harus dalam keadaan idle dengan autocommit nonaktif. Untuk H-1, berikan zona bisnis ke `zone`. Satu tanggal berlaku hingga akhir transfer.

1. Periksa induk dan konflik staging atau partisi, lalu buat staging dalam transaksi persiapan.
2. Baca 78 kolom dari satu snapshot MySQL. Sebelum COPY, periksa ukuran batch terhadap sisa COUNT. Hanya batch terakhir yang boleh lebih kecil.
3. Tambahkan UUID dan tanggal, lalu COPY melalui daftar kolom eksplisit. Satu COMMIT untuk setiap batch. Callback `on_batch` hanya menerima metrik setelah commit terkonfirmasi.
4. Setelah extract berhasil, periksa COUNT, SUM pokokAwal dan metadata di seluruh staging. Dua SUM NULL cocok dengan selisih NULL. Hasil sukses berarti staging tervalidasi. Tidak ada ATTACH, retry atau penghapusan otomatis oleh pipeline. Jika gagal, periksa staging dan status transaksi sebelum tindakan manual.

### [test_outstanding_gadai.py](../../tests/pipelines/test_outstanding_gadai.py)

Semua kasus berikut integrasi lintas database dengan fixture lokal sementara. Gunakan [konfigurasi MySQL tahap 13](EXTRACT.md#menjalankan-tes-lokal) dan [PostgreSQL lokal](LOAD.md#test_outstanding_copypy). Hanya sesi pembaca MySQL uji menyesuaikan ONLY_FULL_GROUP_BY. Jangan gunakan koneksi produksi.

```powershell
python -m pytest -v -s tests/pipelines/test_outstanding_gadai.py -m "not performance"
python -m pytest -v -s tests/pipelines/test_outstanding_gadai.py -m performance
```

| ID | Kasus | Kondisi dan bukti akhir |
|---|---:|---|
| OST_001 | 2 | Bandingkan 80 kolom pada 100 dan 1.000 baris. Untuk ukuran 300, koneksi kedua melihat 300, 600, 900 lalu 1.000 baris. |
| OST_002 | 4 | Sumber kosong, pokok seluruhnya NULL, campuran nol dan NULL, serta pecahan. Periksa COUNT, SUM dan data per ID. |
| OST_003 | 3 | 10.000 baris dengan tiga ukuran batch. Periksa jumlah commit, seluruh nilai dan [metrik](PERFORMANCE.md). |
| OST_004 | 1 | Setelah tiga commit pasang CHECK uji yang menolak baris baru. COPY keempat dibatalkan, 3.000 baris tetap terlihat dan batch kelima tidak dikirim. |
| OST_005 | 1 | Tutup sesi MySQL sesudah commit pertama. Tolak pembacaan terpotong, sisakan dua baris dan jangan nyatakan staging valid. |

Laporan pytest mencatat bukti batch, perbandingan agregat dan hasil pembersihan. Tes menghapus database buatan fixture setelah pemeriksaan lewat koneksi kedua.

## Publikasi outstanding tahap 15

Panggil `transfer(..., publish=True)` untuk memublikasikan snapshot setelah seluruh batch tersimpan. Tanpa opsi ini, tahap 14 tetap berhenti di staging dan `result.publication` bernilai `None`. [Finalisasi](../../etl/pipelines/outstanding_finalization.py) mengunci induk dan staging, memeriksa katalog dan UUID, lalu memvalidasi seluruh staging sekali dalam transaksi yang sama dengan ATTACH, RENAME dan verifikasi.

- `PUBLISHED` pada `result.publication.status` berarti COMMIT terkonfirmasi. Lihat `name` dan `oid` untuk identitas partisi.
- `EMPTY` berarti sumber kosong. Staging dipertahankan dan `result.destination` bernilai `None` karena tidak ada validasi tujuan. Periksa staging sebelum menjalankan transfer berikutnya.
- `FAILED` dalam log berarti rollback terkonfirmasi. Pemanggil menerima exception asli. Jika COMMIT atau ROLLBACK tidak terkonfirmasi, pemanggil menerima `UnconfirmedPublication` dan log mencatat `UNCONFIRMED`. Periksa katalog sebelum mengambil tindakan. Tidak ada pengulangan otomatis.

### [test_outstanding_finalization.py](../../tests/pipelines/test_outstanding_finalization.py)

Gunakan lingkungan lokal tahap 14. Ambil bukti dari sesi pengamat sebelum fixture menghapus database sementara. Laporan sesi berada di `report/*_pytest.md`.

```powershell
python -m pytest -v -s tests/load/test_outstanding_partition.py tests/pipelines/test_outstanding_finalization.py -m "not performance"
python -m pytest -v -s tests/pipelines/test_outstanding_finalization.py -m performance
python -m pytest -v tests/load/test_outstanding_copy.py tests/pipelines/test_outstanding_gadai.py tests/pipelines/test_atomic_finalization.py
```

| ID | Kasus | Kondisi dan bukti |
|---|---:|---|
| OPF_001 | 4 | Dua hari dengan ID gadai sama. B gagal menulis saat validasi dan melihat katalog lama sebelum COMMIT. Setelah sukses kedua hari tersedia dan tanggal ulang ditolak. Error SQL saat ATTACH, RENAME atau verifikasi memulihkan staging dengan OID, COUNT, SUM dan partisi lama tetap sama. |
| OPF_002 | 5 | Staging kosong dengan sumber positif, SUM, UUID, tanggal atau COUNT keliru. Tidak ada partisi baru. |
| OPF_003 | 4 | Transfer lintas database. Sumber kosong memicu peringatan. SUM nol, NULL dan 10.000 baris diuji melalui induk dengan kontrol 80 kolom. |
| OPF_004 | 2 | Simulasi hilangnya konfirmasi COMMIT atau ROLLBACK. Tidak ada percobaan kedua. |
| OPF_005 | 3 | Gangguan extract, COPY atau konfirmasi COMMIT batch mencegah finalisasi. |
| OPF_006 | 1 | Transaksi luar ditolak dan tetap aktif. |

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
