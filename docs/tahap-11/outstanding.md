# Tahap 11 · Analisis outstanding gadai

[Issue #43 dan SQL asli](https://github.com/SahabatCoding/gmn-pipline/issues/43) · [Mapping 77 kolom](mapping.md) · [Bukti pengujian](pengujian.md)

**Keputusan tahap 11** — Pertahankan query production asli beserta 77 kolom, JOIN, filter, GROUP BY dan rumus bisnisnya. Validasi transfer menggunakan `COUNT(*)` dan `SUM(pokokAwal)` pada hasil akhir query. Kolom ke-46 ini mengambil `trans_gadai.nilaiPinjaman` langsung sehingga nilainya tidak bergantung pada perhitungan angsuran atau titipan.

`saldoPokokReal` tetap disalin sesuai hasil query. [Temuan tumpang tindih pembayaran](pengujian.md#pemeriksaan-manual-produksi) diteruskan kepada pemilik aturan bisnis untuk ditinjau. Kecocokan kedua agregat hanya memeriksa jumlah baris dan total pokok awal. Nilai setiap kolom dan kebenaran saldo tetap memerlukan pemeriksaan terpisah.

## Kontrak yang diusulkan

| Keputusan | Dasar |
| --- | --- |
| Snapshot penuh H-1 ke `bronze_promas.outstanding_gadai` | Seluruh gadai yang memenuhi syarat pada satu tanggal. Pisahkan dari tabel transaksi lama. |
| Partisi LIST menurut `as_of_date` | Tetapkan D satu kali berdasarkan hari kalender sebelumnya di zona bisnis. Gunakan D untuk `@tanggalNext`, monitoring, staging, partisi dan percobaan ulang. Zona bisnis masih perlu disepakati. |
| Satu baris per `(as_of_date, "idGadai")` | GROUP BY memakai PK trans_payctrl. ID tidak muncul di 77 kolom asli. Cara memperoleh ID untuk kunci tujuan masih terbuka. Penambahan ID hanya digunakan dalam simulasi diagnostik. |
| Evaluasi UNIQUE pada `(as_of_date, "noSbg")` | MySQL memiliki indeks unik penuh untuk noSbg yang nullable. Beberapa NULL tetap mungkin. Periksa perbedaan kolasi dan keunikan hasil di lingkungan uji sebelum menerapkan constraint. |
| `COUNT(*)` dan `SUM(pokokAwal)` | Metrik transfer disepakati. Terapkan pada populasi yang sama untuk tanggal D dan proses yang sama. |

### Perbedaan dengan ETL sekarang

- [Reader](../../etl/extract/reader.py) mengambil lima kolom tanpa filter tanggal. [Agregat sumber](../../etl/extract/aggregates.py) menghitung semua transaksi dan menjumlahkan nilaiPinjaman. [Snapshot](../../etl/extract/snapshot.py) menjaga konsistensi pembacaan. Parameter tanggal di [staging](../../staging.py) saja belum memfilter sumber. Kelak tetapkan variabel tanggal pada sesi MySQL yang sama dengan kedua SELECT.
- [COPY](../../etl/load/copy.py) menambahkan dua metadata ke lima kolom. [Resume](../../etl/monitoring/resume.py) memeriksa panjang lima dan ID integer di posisi pertama. Kontrak ini tidak menerima 77 alias asli atau 78 kolom usulan.
- [Skema](../../sql/schema.sql) mempartisi trans_gadai berdasarkan tanggal, memakai PK gabungan, UNIQUE noSbg per tanggal dan FK batch_id ke monitoring. [Agregat tujuan](../../etl/validation/aggregates.py) menjumlahkan nilaiPinjaman di staging lama. Pertahankan alur lama selama analisis.

## Batas tanggal

Semua tanggal pencairan, pelunasan, jatuh tempo dan lunas angsuran yang dipakai bertipe DATE. Tidak ada jam pada kolom tersebut. Jika suatu replika memakai DATETIME, batas D pada tengah malam bisa menghilangkan pencairan siang hari.

- Pinjaman masuk jika cair paling lambat D, belum dilunasi atau lunas setelah D dan status berbeda dari WO. Status NULL juga tersaring oleh operator `!=`. Pelunasan tepat D keluar.
- Jadwal luar masuk bila `tglLunas` NULL atau lebih dari D. Subquery TCicilan menjumlahkan cicilan yang jatuh tempo setelah D dan lunas sebelum jatuh tempo, selama pinjaman belum lunas pada D. Tanggal lunas NULL gagal pada perbandingan ini.
- Lunas setelah D tetapi sebelum jatuh tempo dapat masuk **kedua** perhitungan. Konfirmasi apakah titipan hanya mengakui `S.tglLunas <= D` serta apakah tanggal pembayaran C juga harus dibatasi. Tanggal contoh di SQL bukan nilai tetap untuk cron.
- Status WO, profil nasabah, master outlet, persetujuan JF dan pendanaan dengan tglUnpledging NULL mencerminkan keadaan saat dibaca. Snapshot konsisten tidak memulihkan riwayat master pada D. Konfirmasi apakah laporan harus merekonstruksi kondisi historis.

## Relasi

Jumlah pasangan per baris kiri berasal dari indeks dan syarat SQL. INNER tanpa pasangan menghilangkan baris, LEFT tanpa pasangan memberi NULL. PK membatasi maksimal satu pasangan. Untuk 0–N setiap pasangan tambahan menggandakan kontribusi baris kiri sebelum pengelompokan. Dua baris terakhir sebelum TCicilan berada di subquery dengan sumber trans_payment_schedule S.

| Jenis | Sisi kanan dan alias | Syarat | Pasangan |
| --- | --- | --- | --- |
| INNER | `trans_gadai` | `trans_gadai.idGadai = trans_payctrl.idGadai` | 0–1 (PK) |
| INNER | `tblcabang` | `tblcabang.idCabang = trans_gadai.idCabang` | 0–1 (PK) |
| INNER | `tblcabang cabang` | `cabang.idCabang = tblcabang.headCabang` | 0–1 (PK) |
| INNER | `tblwilayah` | `tblwilayah.idWilayah = tblcabang.idWilayah` | 0–1 (PK) |
| INNER | `tblproduk` | `tblproduk.idProduk = trans_gadai.idProduk` | 0–1 (PK) |
| INNER | `tblcustomer` | `tblcustomer.idCustomer = trans_payctrl.idCustomer` | 0–1 (PK) |
| INNER | `tblarea` | `tblarea.idArea = tblcabang.idArea` | 0–1 (PK) |
| LEFT | `tblkelurahan` | `tblkelurahan.idKelurahan = tblcustomer.idKelurahanKtp` | 0–1 (PK) |
| LEFT | `tblkelurahan domisili` | `domisili.idKelurahan = tblcustomer.idKelurahanDomisili` | 0–1 (PK) |
| LEFT | `tblpekerjaan` | `tblpekerjaan.idPekerjaan = tblcustomer.idPekerjaan` | 0–1 (PK) |
| LEFT | `tblsektorekonomi` | `tblsektorekonomi.idSektorEkonomi = tblcustomer.idSektorEkonomi` | 0–1 (PK) |
| INNER | `tran_taksiran` | `tran_taksiran.idTaksiran = trans_gadai.idTaksiran` | 0–1 (PK) |
| LEFT | `tran_fapg` | `tran_fapg.idFAPG = trans_gadai.idFAPG` | 0–1 (PK) |
| LEFT | `trans_payment_schedule` | `( trans_payment_schedule.idGadai = trans_payctrl.idGadai AND ( trans_payment_schedule.tglLunas IS NULL OR trans_payment_schedule.tglLunas > @tanggalNext ) )` | 0–N |
| LEFT | `trans_gadaijf` | `trans_gadaijf.idGadai = trans_gadai.idGadai` | 0–1 (PK) |
| LEFT | `tblsettingjf` | `(tblsettingjf.idJf = trans_gadaijf.idJf && trans_gadaijf.isApprove = 1)` | 0–1 (PK) |
| LEFT | `tbltujuantransaksi` | `tbltujuantransaksi.idTujuanTransaksi = trans_gadai.idTujuanTransaksi` | 0–1 (PK) |
| LEFT | `trans_fundingdetail` | `(trans_fundingdetail.idGadai = trans_gadai.idGadai && trans_fundingdetail.tglUnpledging IS NULL)` | 0–N |
| LEFT | `trans_funding` | `trans_funding.idFunding = trans_fundingdetail.idFunding` | 0–1 (PK) |
| LEFT | `tblpartner` | `tblpartner.idPartner = trans_funding.idPartner` | 0–1 (PK) |
| LEFT | `tblkontak_emergency emergency` | `emergency.id = tblcustomer.idKontakEmergency` | 0–1 (PK) |
| LEFT | `tblpekerjaan pekerjaanPasangan` | `pekerjaanPasangan.idPekerjaan = tblcustomer.idPekerjaanPasangan` | 0–1 (PK) |
| LEFT | `tblsumberdana sumberdana` | `sumberdana.idSumberDana = tblcustomer.idSumberDana` | 0–1 (PK) |
| INNER | `trans_pembayarancicilan C` | `C.idGadai = S.idGadai AND C.angsuranKe = S.angsuranKe` | 0–N |
| INNER | `trans_payctrl P` | `P.idGadai = S.idGadai` | 0–1 (PK) |
| LEFT | TCicilan | `TCicilan.idGadai = trans_payctrl.idGadai` | 0–1 setelah GROUP BY |

### Risiko yang perlu diselesaikan

1. Jadwal memiliki PK idPaySchedule. Indeks gabungan jadwal tidak menjamin satu baris per angsuran. Detail pendanaan ber-PK idFundingDetail dan indeks idGadai tidak unik. Dua jadwal × dua detail aktif menghasilkan empat baris. Pertimbangkan agregasi jadwal per gadai sebelum JOIN dan sepakati cara menampilkan beberapa pendana. SUM(DISTINCT nominal) bisa menghapus dua angsuran sah dengan nilai sama.
2. C unik pada kombinasi idGadai, tglPembayaran dan angsuranKe. JOIN memakai dua dari tiga kolom. Jika C hanya membuktikan keberadaan pembayaran, evaluasi EXISTS. Jika pembayaran parsial bermakna, tentukan nominal yang seharusnya dihitung.
3. trans_gadaijf ber-PK idGadai. Syarat isApprove = 1 hanya membatasi tblsettingjf. ID, rate dan porsi JF masih bisa tampil meskipun nama pendana NULL.
4. TCicilan memilih tglAwal, tglJatuhTempo dan tglLunas tanpa agregasi. Nilainya bisa bervariasi per gadai dan tidak dipakai oleh SELECT luar. Di luar, bankFunding dapat bervariasi per gadai. ONLY_FULL_GROUP_BY berpotensi menolak SQL. Dalam mode permisif nilai terpilih bisa tidak deterministik. Verifikasi kedua GROUP BY di MySQL uji tanpa mengubah mode server.

## Validasi transfer yang disepakati

Gunakan sesi dan snapshot MySQL yang sama untuk agregat dan ekstraksi. Tetapkan `@tanggalNext` sekali untuk tanggal posisi D. Bungkus SELECT asli tanpa titik koma akhir sebagai `q` agar agregasi dilakukan **sesudah GROUP BY**. Menghitung langsung dari seluruh `trans_gadai` akan memasukkan pinjaman di luar cakupan laporan.

Contoh berikut memakai placeholder. Nama staging masih berupa rancangan.

```sql
-- MySQL
SELECT COUNT(*) AS source_count, SUM(q.pokokAwal) AS source_sum
FROM (
    <SELECT production asli>
) AS q;

-- PostgreSQL
SELECT COUNT(*) AS destination_count, SUM("pokokAwal") AS destination_sum
FROM <staging tujuan>
WHERE as_of_date = :D AND batch_id = :batch_id;
```

- Monitoring tetap menggunakan `count_difference = source_count - destination_count` dan `sum_difference = source_sum - destination_sum`. Untuk kedua total yang terisi, harapkan kedua selisih nol setelah menerapkan aturan presisi yang sama.
- `COUNT(*)` mencakup baris dengan pokok NULL. SUM mengabaikan NULL. Hasil kosong memberi (0, NULL), seluruh pokok NULL memberi (N, NULL). Jika hanya satu SUM yang NULL, hasil berbeda. Jika keduanya NULL, pertahankan selisih NULL dan bandingkan dengan aturan NULL yang konsisten.
- Sumber bertipe DOUBLE. Presisi dan pembulatan harus diverifikasi pada kedua mesin. DECIMAL(24,2) dan NUMERIC(24,2) masih kandidat. Jika disepakati, konversi per nilai sebelum SUM di kedua sisi tanpa mengubah SELECT production.
- Untuk sampel terbatas, pastikan agregat dan detail berasal dari baris yang persis sama. LIMIT terpisah tanpa urutan unik tidak menjamin sampel identik.

## Catatan untuk pemilik aturan bisnis

Untuk produk jenis 2, `saldoPokok` menjumlahkan pokok jadwal yang belum lunas pada D. `saldoPokokReal` menambah pokok TCicilan jika ada lalu membulatkan hasil per gadai ke dua desimal. Jika TCicilan kosong, tambahannya nol meskipun `titipanPokok` memakai titipan dari trans_payctrl. Untuk produk lain keduanya memakai nilaiPinjaman tanpa ROUND.

Usulan perubahan JOIN dan tanggal di atas hanya bahan evaluasi bisnis. Keputusan tahap ini mempertahankan rumus asli. Tabel tujuan, kunci, zona bisnis H-1, metadata ekspresi dan presisi masih perlu diverifikasi. Tidak ada perubahan ETL, skema atau cron.
