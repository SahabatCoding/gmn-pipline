SET @tanggalNext := '2026-12-27';

SELECT
    trans_payctrl.idGadai AS idGadai,
    -- Produk dan jaringan outlet
    tblproduk.kodeProduk AS produk,
    tblcabang.kodeCabang AS kodeOutlet,
    tblcabang.namaCabang AS namaOutlet,
    cabang.kodeCabang,
    cabang.namaCabang,
    tblwilayah.kd_wilayah AS kodeWilayah,
    tblwilayah.namaWilayah,
    tblarea.namaArea,
    -- Kontrak dan identitas nasabah
    trans_gadai.noSbg,
    tblcustomer.cif AS noCif,
    tblcustomer.namaCustomer,
    tblcustomer.noKtp,
    tblcustomer.tempatLahir,
    tblcustomer.tanggalLahir,
    tblcustomer.jenisKelamin,
    tblcustomer.statusPerkawinan AS statusPernikahan,
    tblpekerjaan.namaPekerjaan AS pekerjaan,
    sumberdana.namaSumberDana AS sumberDana,
    pekerjaanPasangan.namaPekerjaan AS pekerjaanPasangan,
    -- Alamat KTP
    REPLACE(
        REPLACE(
            REPLACE(
                REPLACE(
                    REPLACE(alamatKtp, ';', ''),
                    CHAR(13), ' '),
                CHAR(10), ' '),
            '|', ' '),
        '\t', '') AS alamatKtp,
    tblcustomer.rtKtp,
    tblcustomer.rwKtp,
    tblkelurahan.namakelurahan,
    tblkelurahan.namaKecamatan,
    tblkelurahan.namaKabupaten,
    tblkelurahan.namaProvinsi,
    tblkelurahan.kodepos,
    -- Alamat domisili
    IF(
        tblcustomer.alamatDomisili != '',
        REPLACE(
            REPLACE(
                REPLACE(
                    REPLACE(
                        REPLACE(tblcustomer.alamatDomisili, ';', ''),
                        CHAR(13), ' '),
                    CHAR(10), ' '),
                '|', ' '),
            '\t', ''),
        REPLACE(
            REPLACE(
                REPLACE(
                    REPLACE(
                        REPLACE(tblcustomer.alamatKtp, ';', ''),
                        CHAR(13), ' '),
                    CHAR(10), ' '),
                '|', ' '),
            '\t', '')
    ) AS alamatDomisili,
    IF(
        tblcustomer.alamatDomisili != '',
        tblcustomer.rtDomisili,
        tblcustomer.rtKtp
    ) AS rtDomisili,
    IF(
        tblcustomer.alamatDomisili != '',
        tblcustomer.rwDomisili,
        tblcustomer.rwKtp
    ) AS rwDomisili,
    IF(
        tblcustomer.alamatDomisili != '',
        domisili.namakelurahan,
        tblkelurahan.namakelurahan
    ) AS kelurahanDomisili,
    IF(
        tblcustomer.alamatDomisili != '',
        domisili.namaKecamatan,
        tblkelurahan.namaKecamatan
    ) AS kecamatanDomisili,
    IF(
        tblcustomer.alamatDomisili != '',
        domisili.namaKabupaten,
        tblkelurahan.namaKabupaten
    ) AS kabupatenDomisili,
    IF(
        tblcustomer.alamatDomisili != '',
        domisili.namaProvinsi,
        tblkelurahan.namaProvinsi
    ) AS provinsiDomisili,
    IF(
        tblcustomer.alamatDomisili != '',
        domisili.kodepos,
        tblkelurahan.kodepos
    ) AS kodePosDomisili,
    -- Kontak dan sektor ekonomi
    tblcustomer.hp AS noHp,
    tblsektorekonomi.namaSektorEkonomi,
    -- Pencairan, jatuh tempo dan OVD
    trans_payctrl.tanggalPencairan AS tanggalCair,
    trans_gadai.tglJatuhTempo,
    IF(
        tblproduk.idJenisProduk = 2,
        trans_payctrl.tanggalJtCicilan,
        trans_gadai.tglJatuhTempo
    ) AS tglJatuhTempoCicilan,
    IF(tblproduk.idJenisProduk = 2, trans_payctrl.angsuranKe, 1) AS angsuranKe,
    IF(
        tblproduk.idJenisProduk = 2,
        DATEDIFF(@tanggalNext, trans_payctrl.tanggalJtCicilan),
        DATEDIFF(@tanggalNext, trans_gadai.tglJatuhTempo)
    ) AS ovd,
    -- Tenor, LTV dan saldo pinjaman
    trans_gadai.lamaPinjaman AS tenor,
    trans_gadai.rateFlat,
    ROUND((trans_gadai.nilaiPinjaman / tran_taksiran.totalTaksiran) * 100, 2) AS ltv,
    trans_gadai.nilaiPinjaman AS pokokAwal,
    IF(
        tblproduk.idJenisProduk = 2,
        SUM(trans_payment_schedule.pokokAngsuran),
        trans_gadai.nilaiPinjaman
    ) AS saldoPokok,
    trans_payctrl.bungaFull AS bungaPinjaman,
    IF(
        tblproduk.idJenisProduk = 2,
        SUM(trans_payment_schedule.bungaAngsuran),
        trans_payctrl.bungaFull
    ) AS saldoBunga,
    trans_gadai.biayaAdmin,
    -- Pendanaan dan status pinjaman
    tblpartner.namaPartner AS bankFunding,
    trans_gadaijf.idJf,
    tblsettingjf.namaPendana,
    trans_gadaijf.rateJf,
    trans_gadaijf.porsiJf,
    trans_payctrl.statusPinjaman,
    -- Taksiran dan informasi transaksi
    tran_taksiran.totalTaksiran,
    tran_taksiran.sumBeratBersih,
    tran_taksiran.avgKarat,
    tran_fapg.stleAntam AS stle,
    tbltujuantransaksi.namaTujuanTransaksi,
    trans_gadai.statusAplikasi,
    trans_gadai.idAsalJaminan,
    tblcustomer.telepon,
    trans_payctrl.adminPenjualanHutang,
    -- Rincian jaminan
    tran_taksiran.jumlahBarang,
    REPLACE(
        REPLACE(
            REPLACE(
                REPLACE(
                    REPLACE(tran_taksiran.namaJaminan, ';', ''),
                    CHAR(13), ' '),
                CHAR(10), ' '),
            '|', ' '),
        '\t', '') AS namaJaminan,
    tran_taksiran.karat,
    tran_taksiran.beratKotor,
    tran_taksiran.beratBersih,
    tran_fapg.stleBuyback,
    -- Kontak tambahan
    tblcustomer.noWhatsApp,
    tblcustomer.noEmergency,
    emergency.status_kontak AS 'PemilikNoEmergency',
    -- Titipan dan saldo pokok riil
    IF(
        TCicilan.idGadai IS NOT NULL,
        TCicilan.pokokAngsuran,
        trans_payctrl.titipan
    ) AS titipanPokok,
    IF(TCicilan.idGadai IS NOT NULL, TCicilan.bungaAngsuran, 0) AS bungaAngsuran,
    IF(
        tblproduk.idJenisProduk = 2,
        ROUND(
            SUM(trans_payment_schedule.pokokAngsuran)
            + IF(TCicilan.idGadai IS NOT NULL, TCicilan.pokokAngsuran, 0),
            2
        ),
        trans_gadai.nilaiPinjaman
    ) AS saldoPokokReal
FROM trans_payctrl
INNER JOIN trans_gadai
    ON trans_gadai.idGadai = trans_payctrl.idGadai
INNER JOIN tblcabang
    ON tblcabang.idCabang = trans_gadai.idCabang
INNER JOIN tblcabang AS cabang
    ON cabang.idCabang = tblcabang.headCabang
INNER JOIN tblwilayah
    ON tblwilayah.idWilayah = tblcabang.idWilayah
INNER JOIN tblproduk
    ON tblproduk.idProduk = trans_gadai.idProduk
INNER JOIN tblcustomer
    ON tblcustomer.idCustomer = trans_payctrl.idCustomer
INNER JOIN tblarea
    ON tblarea.idArea = tblcabang.idArea
LEFT JOIN tblkelurahan
    ON tblkelurahan.idKelurahan = tblcustomer.idKelurahanKtp
LEFT JOIN tblkelurahan AS domisili
    ON domisili.idKelurahan = tblcustomer.idKelurahanDomisili
LEFT JOIN tblpekerjaan
    ON tblpekerjaan.idPekerjaan = tblcustomer.idPekerjaan
LEFT JOIN tblsektorekonomi
    ON tblsektorekonomi.idSektorEkonomi = tblcustomer.idSektorEkonomi
INNER JOIN tran_taksiran
    ON tran_taksiran.idTaksiran = trans_gadai.idTaksiran
LEFT JOIN tran_fapg
    ON tran_fapg.idFAPG = trans_gadai.idFAPG
LEFT JOIN trans_payment_schedule
    ON (
        trans_payment_schedule.idGadai = trans_payctrl.idGadai
        AND (
            trans_payment_schedule.tglLunas IS NULL
            OR trans_payment_schedule.tglLunas > @tanggalNext
        )
    )
LEFT JOIN trans_gadaijf
    ON trans_gadaijf.idGadai = trans_gadai.idGadai
LEFT JOIN tblsettingjf
    ON (tblsettingjf.idJf = trans_gadaijf.idJf
        && trans_gadaijf.isApprove = 1)
LEFT JOIN tbltujuantransaksi
    ON tbltujuantransaksi.idTujuanTransaksi = trans_gadai.idTujuanTransaksi
LEFT JOIN trans_fundingdetail
    ON (trans_fundingdetail.idGadai = trans_gadai.idGadai
        && trans_fundingdetail.tglUnpledging IS NULL)
LEFT JOIN trans_funding
    ON trans_funding.idFunding = trans_fundingdetail.idFunding
LEFT JOIN tblpartner
    ON tblpartner.idPartner = trans_funding.idPartner
LEFT JOIN tblkontak_emergency AS emergency
    ON emergency.id = tblcustomer.idKontakEmergency
LEFT JOIN tblpekerjaan AS pekerjaanPasangan
    ON pekerjaanPasangan.idPekerjaan = tblcustomer.idPekerjaanPasangan
LEFT JOIN tblsumberdana AS sumberdana
    ON sumberdana.idSumberDana = tblcustomer.idSumberDana
-- Angsuran yang lunas sebelum jatuh tempo
LEFT JOIN (
    SELECT
        S.idGadai,
        S.tglAwal,
        S.tglJatuhTempo,
        S.tglLunas,
        SUM(S.pokokAngsuran) AS pokokAngsuran,
        SUM(S.bungaAngsuran) AS bungaAngsuran
    FROM trans_payment_schedule S
    INNER JOIN trans_pembayarancicilan C
        ON C.idGadai = S.idGadai
       AND C.angsuranKe = S.angsuranKe
    INNER JOIN trans_payctrl P
        ON P.idGadai = S.idGadai
    WHERE S.tglJatuhTempo > @tanggalNext
      AND S.tglJatuhTempo > S.tglLunas
      AND (
          P.tanggalPelunasan IS NULL
          OR P.tanggalPelunasan > @tanggalNext
      )
    GROUP BY S.idGadai
) AS TCicilan
    ON TCicilan.idGadai = trans_payctrl.idGadai
-- Pinjaman outstanding pada tanggal posisi
WHERE trans_payctrl.statusPinjaman != 'WO'
  AND trans_payctrl.tanggalPencairan <= @tanggalNext
  AND (
      trans_payctrl.tanggalPelunasan > @tanggalNext
      OR trans_payctrl.tanggalPelunasan IS NULL
  )
GROUP BY trans_payctrl.idGadai;
