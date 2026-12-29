# Mapping outstanding gadai · Tahap 11

[Analisis dan keputusan](outstanding.md) · [SQL asli di issue #43](https://github.com/SahabatCoding/gmn-pipline/issues/43)

## Cara membaca bukti

Pada 29 Desember 2026, pemeriksaan baca-saja atas `information_schema.COLUMNS` dan `STATISTICS` mencakup 22 tabel, 840 definisi kolom dan 155 entri kolom indeks. Seluruh 114 referensi kolom fisik berbeda pada SQL ditemukan. Pemeriksaan dibatasi ke skema aktif dan daftar tabel di issue. Tidak ada pembacaan isi tabel bisnis.

- **Sumber terverifikasi** memuat tipe fisik menurut urutan kemunculan kolom berbeda, termasuk kondisi IF. Tanda `?` berarti boleh NULL dan `!` berarti NOT NULL. Nama alias tabel mengikuti [daftar JOIN](outstanding.md#relasi). Dua alias kelurahan memakai tipe yang sama. `TCicilan` berasal dari jadwal S dengan SUM atas pokok dan bunga.
- **Hasil perkiraan** mengikuti SQL. Tipe hasil ekspresi, panjang hasil IF/REPLACE dan flag NULL dari driver belum diverifikasi dengan MySQL uji. Kolom NULL menunjukkan kemungkinan logis setelah filter dan LEFT JOIN. `statusPinjaman` nullable di sumber tetapi NULL tersaring.
- `bersih` menyingkat lima REPLACE yang menghapus titik koma dan tab serta mengganti CR, LF dan garis vertikal dengan spasi. SQL asli memakai `alamatKtp` tanpa alias tabel. Di antara 22 tabel hanya `tblcustomer` memiliki kolom itu.
- `int(11)` pada kolom terkait merupakan INT bertanda 32 bit. Angka 11 menunjukkan lebar tampilan. `ovd` bisa negatif. Simpan CIF, KTP, kode pos dan kontak sebagai teks agar nol awal tetap ada. RT dan RW sudah berupa integer. `karat`, `beratKotor` dan `beratBersih` berupa teks meskipun namanya menunjukkan besaran.
- ¹ Kandidat NUMERIC untuk nominal masih memerlukan aturan konversi. DOUBLE sumber tidak memiliki skala desimal tetap. Jangan menyimpulkan presisi dari ROUND atau memilih NUMERIC(p,s) sebelum menguji rentang dan aturan pembulatan. Untuk salinan mentah yang mempertahankan sifat floating point, padanannya DOUBLE PRECISION. Konfirmasi arti bisnis `stle` dan `stleBuyback` sebelum menetapkan tipe akhir.
- Gunakan tanda petik ganda di PostgreSQL untuk mempertahankan kapitalisasi alias, termasuk `"PemilikNoEmergency"`.

## Metrik validasi transfer

Gunakan `COUNT(*)` dan `SUM(pokokAwal)` dari hasil akhir 77 kolom. Kolom 46 (`pokokAwal`) berasal langsung dari `trans_gadai.nilaiPinjaman` yang bertipe DOUBLE nullable. Kolom 77 (`saldoPokokReal`) tetap mengikuti rumus asli dan hanya dipakai dalam analisis saldo. Lihat [aturan perbandingan](outstanding.md#validasi-transfer-yang-disepakati).

## Kolom di luar 77 keluaran asli

| Kolom | Asal | Kandidat PostgreSQL | Posisi |
| --- | --- | --- | --- |
| idGadai | trans_payctrl.idGadai, int(11) NOT NULL, PK | INTEGER NOT NULL | Hanya dalam salinan diagnostik. Sumber ID untuk ETL masih perlu diputuskan |
| batch_id | UUID monitoring dari ETL | UUID NOT NULL | Metadata COPY |
| as_of_date | Tanggal posisi yang dipakai query | DATE NOT NULL | Metadata COPY dan kunci partisi |

SELECT production tetap memiliki 77 kolom. Dua metadata COPY menjadikan jumlahnya 79. Rancangan 80 kolom hanya berlaku jika tersedia sumber ID tambahan yang disepakati.

## Urutan asli

| No. | Alias | Sumber atau ekspresi | Sumber terverifikasi | Hasil perkiraan | Bisa NULL | Kandidat PostgreSQL |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `produk` | `tblproduk.kodeProduk` | varchar(20)? | varchar(20) | Ya | VARCHAR(20) |
| 2 | `kodeOutlet` | `tblcabang.kodeCabang` | varchar(10)? | varchar(10) | Ya | VARCHAR(10) |
| 3 | `namaOutlet` | `tblcabang.namaCabang` | varchar(100)? | varchar(100) | Ya | VARCHAR(100) |
| 4 | `kodeCabang` | `cabang.kodeCabang` | varchar(10)? | varchar(10) | Ya | VARCHAR(10) |
| 5 | `namaCabang` | `cabang.namaCabang` | varchar(100)? | varchar(100) | Ya | VARCHAR(100) |
| 6 | `kodeWilayah` | `tblwilayah.kd_wilayah` | varchar(50)? | varchar(50) | Ya | VARCHAR(50) |
| 7 | `namaWilayah` | `tblwilayah.namaWilayah` | varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 8 | `namaArea` | `tblarea.namaArea` | varchar(100)? | varchar(100) | Ya | VARCHAR(100) |
| 9 | `noSbg` | `trans_gadai.noSbg` | varchar(20)? | varchar(20) | Ya | VARCHAR(20) |
| 10 | `noCif` | `tblcustomer.cif` | varchar(25)? | varchar(25) | Ya | VARCHAR(25) |
| 11 | `namaCustomer` | `tblcustomer.namaCustomer` | varchar(200)? | varchar(200) | Ya | VARCHAR(200) |
| 12 | `noKtp` | `tblcustomer.noKtp` | varchar(20)? | varchar(20) | Ya | VARCHAR(20) |
| 13 | `tempatLahir` | `tblcustomer.tempatLahir` | varchar(60)? | varchar(60) | Ya | VARCHAR(60) |
| 14 | `tanggalLahir` | `tblcustomer.tanggalLahir` | date? | date | Ya | DATE |
| 15 | `jenisKelamin` | `tblcustomer.jenisKelamin` | enum('Laki-Laki','Perempuan')? | enum('Laki-Laki','Perempuan') | Ya | TEXT |
| 16 | `statusPernikahan` | `tblcustomer.statusPerkawinan` | enum('Menikah','Belum Menikah','Duda & Janda')? | enum('Menikah','Belum Menikah','Duda & Janda') | Ya | TEXT |
| 17 | `pekerjaan` | `tblpekerjaan.namaPekerjaan` | varchar(250)? | varchar(250) | Ya | VARCHAR(250) |
| 18 | `sumberDana` | `sumberdana.namaSumberDana` | varchar(100)? | varchar(100) | Ya | VARCHAR(100) |
| 19 | `pekerjaanPasangan` | `pekerjaanPasangan.namaPekerjaan` | varchar(250)? | varchar(250) | Ya | VARCHAR(250) |
| 20 | `alamatKtp` | `bersih(tblcustomer.alamatKtp)` | varchar(255)? | string | Ya | TEXT |
| 21 | `rtKtp` | `tblcustomer.rtKtp` | int(11)? | int(11) | Ya | INTEGER |
| 22 | `rwKtp` | `tblcustomer.rwKtp` | int(11)? | int(11) | Ya | INTEGER |
| 23 | `namakelurahan` | `tblkelurahan.namakelurahan` | varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 24 | `namaKecamatan` | `tblkelurahan.namaKecamatan` | varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 25 | `namaKabupaten` | `tblkelurahan.namaKabupaten` | varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 26 | `namaProvinsi` | `tblkelurahan.namaProvinsi` | varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 27 | `kodepos` | `tblkelurahan.kodepos` | varchar(5)? | varchar(5) | Ya | VARCHAR(5) |
| 28 | `alamatDomisili` | `bersih(IF(alamatDomisili terisi, tblcustomer.alamatDomisili, tblcustomer.alamatKtp))` | varchar(255)?, varchar(255)? | string | Ya | TEXT |
| 29 | `rtDomisili` | `IF( tblcustomer.alamatDomisili != '', tblcustomer.rtDomisili, tblcustomer.rtKtp )` | varchar(255)?, int(11)?, int(11)? | int(11) | Ya | INTEGER |
| 30 | `rwDomisili` | `IF( tblcustomer.alamatDomisili != '', tblcustomer.rwDomisili, tblcustomer.rwKtp )` | varchar(255)?, int(11)?, int(11)? | int(11) | Ya | INTEGER |
| 31 | `kelurahanDomisili` | `IF( tblcustomer.alamatDomisili != '', domisili.namakelurahan, tblkelurahan.namakelurahan )` | varchar(255)?, varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 32 | `kecamatanDomisili` | `IF( tblcustomer.alamatDomisili != '', domisili.namaKecamatan, tblkelurahan.namaKecamatan )` | varchar(255)?, varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 33 | `kabupatenDomisili` | `IF( tblcustomer.alamatDomisili != '', domisili.namaKabupaten, tblkelurahan.namaKabupaten )` | varchar(255)?, varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 34 | `provinsiDomisili` | `IF( tblcustomer.alamatDomisili != '', domisili.namaProvinsi, tblkelurahan.namaProvinsi )` | varchar(255)?, varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 35 | `kodePosDomisili` | `IF( tblcustomer.alamatDomisili != '', domisili.kodepos, tblkelurahan.kodepos )` | varchar(255)?, varchar(5)? | varchar(5) | Ya | VARCHAR(5) |
| 36 | `noHp` | `tblcustomer.hp` | varchar(16)? | varchar(16) | Ya | VARCHAR(16) |
| 37 | `namaSektorEkonomi` | `tblsektorekonomi.namaSektorEkonomi` | varchar(150)? | varchar(150) | Ya | VARCHAR(150) |
| 38 | `tanggalCair` | `trans_payctrl.tanggalPencairan` | date! | date | Tidak | DATE |
| 39 | `tglJatuhTempo` | `trans_gadai.tglJatuhTempo` | date? | date | Ya | DATE |
| 40 | `tglJatuhTempoCicilan` | `IF( tblproduk.idJenisProduk = 2, trans_payctrl.tanggalJtCicilan, trans_gadai.tglJatuhTempo )` | int(11)?, date?, date? | date | Ya | DATE |
| 41 | `angsuranKe` | `IF(tblproduk.idJenisProduk = 2, trans_payctrl.angsuranKe, 1)` | int(11)?, int(11)? | integer | Ya | INTEGER |
| 42 | `ovd` | `IF( tblproduk.idJenisProduk = 2, DATEDIFF(@tanggalNext, trans_payctrl.tanggalJtCicilan), DATEDIFF(@tanggalNext, trans_gadai.tglJatuhTempo) )` | int(11)?, date?, date? | integer | Ya | INTEGER |
| 43 | `tenor` | `trans_gadai.lamaPinjaman` | int(11)? | int(11) | Ya | INTEGER |
| 44 | `rateFlat` | `trans_gadai.rateFlat` | double? | double | Ya | DOUBLE PRECISION |
| 45 | `ltv` | `ROUND((trans_gadai.nilaiPinjaman / tran_taksiran.totalTaksiran) * 100, 2)` | double?, double? | double | Ya | DOUBLE PRECISION |
| 46 | `pokokAwal` | `trans_gadai.nilaiPinjaman` | double? | double | Ya | NUMERIC¹ |
| 47 | `saldoPokok` | `IF( tblproduk.idJenisProduk = 2, SUM(trans_payment_schedule.pokokAngsuran), trans_gadai.nilaiPinjaman )` | int(11)?, double?, double? | double | Ya | NUMERIC¹ |
| 48 | `bungaPinjaman` | `trans_payctrl.bungaFull` | double? | double | Ya | NUMERIC¹ |
| 49 | `saldoBunga` | `IF( tblproduk.idJenisProduk = 2, SUM(trans_payment_schedule.bungaAngsuran), trans_payctrl.bungaFull )` | int(11)?, double?, double? | double | Ya | NUMERIC¹ |
| 50 | `biayaAdmin` | `trans_gadai.biayaAdmin` | double? | double | Ya | NUMERIC¹ |
| 51 | `bankFunding` | `tblpartner.namaPartner` | varchar(200)? | varchar(200) | Ya | VARCHAR(200) |
| 52 | `idJf` | `trans_gadaijf.idJf` | int(11)? | int(11) | Ya | INTEGER |
| 53 | `namaPendana` | `tblsettingjf.namaPendana` | varchar(200)? | varchar(200) | Ya | VARCHAR(200) |
| 54 | `rateJf` | `trans_gadaijf.rateJf` | double? | double | Ya | DOUBLE PRECISION |
| 55 | `porsiJf` | `trans_gadaijf.porsiJf` | double? | double | Ya | DOUBLE PRECISION |
| 56 | `statusPinjaman` | `trans_payctrl.statusPinjaman` | enum('Aktif','Lunas','BJDP','Dijual','WO')? | enum('Aktif','Lunas','BJDP','Dijual','WO') | Tidak | TEXT |
| 57 | `totalTaksiran` | `tran_taksiran.totalTaksiran` | double? | double | Ya | NUMERIC¹ |
| 58 | `sumBeratBersih` | `tran_taksiran.sumBeratBersih` | double? | double | Ya | DOUBLE PRECISION |
| 59 | `avgKarat` | `tran_taksiran.avgKarat` | double? | double | Ya | DOUBLE PRECISION |
| 60 | `stle` | `tran_fapg.stleAntam` | double? | double | Ya | NUMERIC¹ |
| 61 | `namaTujuanTransaksi` | `tbltujuantransaksi.namaTujuanTransaksi` | varchar(100)? | varchar(100) | Ya | VARCHAR(100) |
| 62 | `statusAplikasi` | `trans_gadai.statusAplikasi` | varchar(50)? | varchar(50) | Ya | VARCHAR(50) |
| 63 | `idAsalJaminan` | `trans_gadai.idAsalJaminan` | int(11)? | int(11) | Ya | INTEGER |
| 64 | `telepon` | `tblcustomer.telepon` | varchar(16)? | varchar(16) | Ya | VARCHAR(16) |
| 65 | `adminPenjualanHutang` | `trans_payctrl.adminPenjualanHutang` | double? | double | Ya | NUMERIC¹ |
| 66 | `jumlahBarang` | `tran_taksiran.jumlahBarang` | int(11)? | int(11) | Ya | INTEGER |
| 67 | `namaJaminan` | `bersih(tran_taksiran.namaJaminan)` | text? | string | Ya | TEXT |
| 68 | `karat` | `tran_taksiran.karat` | varchar(255)? | varchar(255) | Ya | VARCHAR(255) |
| 69 | `beratKotor` | `tran_taksiran.beratKotor` | text? | text | Ya | TEXT |
| 70 | `beratBersih` | `tran_taksiran.beratBersih` | varchar(255)? | varchar(255) | Ya | VARCHAR(255) |
| 71 | `stleBuyback` | `tran_fapg.stleBuyback` | double? | double | Ya | NUMERIC¹ |
| 72 | `noWhatsApp` | `tblcustomer.noWhatsApp` | varchar(14)? | varchar(14) | Ya | VARCHAR(14) |
| 73 | `noEmergency` | `tblcustomer.noEmergency` | varchar(14)? | varchar(14) | Ya | VARCHAR(14) |
| 74 | `PemilikNoEmergency` | `emergency.status_kontak` | varchar(50)? | varchar(50) | Ya | VARCHAR(50) |
| 75 | `titipanPokok` | `IF( TCicilan.idGadai IS NOT NULL, TCicilan.pokokAngsuran, trans_payctrl.titipan )` | int(11)?, double?, double? | double | Ya | NUMERIC¹ |
| 76 | `bungaAngsuran` | `IF(TCicilan.idGadai IS NOT NULL, TCicilan.bungaAngsuran, 0)` | int(11)?, double? | double | Ya | NUMERIC¹ |
| 77 | `saldoPokokReal` | `IF( tblproduk.idJenisProduk = 2, ROUND( SUM(trans_payment_schedule.pokokAngsuran) + IF(TCicilan.idGadai IS NOT NULL, TCicilan.pokokAngsuran, 0), 2 ), trans_gadai.nilaiPinjaman )` | int(11)?, double?, int(11)?, double? | double | Ya | NUMERIC¹ |
