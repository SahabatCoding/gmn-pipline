CREATE TABLE trans_payctrl (
    idGadai INT PRIMARY KEY,
    tanggalPencairan DATE NOT NULL,
    tanggalJtCicilan DATE,
    angsuranKe INT,
    bungaFull DOUBLE,
    statusPinjaman ENUM('Aktif','Lunas','BJDP','Dijual','WO'),
    adminPenjualanHutang DOUBLE,
    titipan DOUBLE,
    idCustomer INT,
    tanggalPelunasan DATE,
    KEY (tanggalPencairan),
    KEY (tanggalPelunasan),
    KEY (statusPinjaman)
) ENGINE=InnoDB;

CREATE TABLE tblproduk (
    idProduk INT PRIMARY KEY,
    kodeProduk VARCHAR(20),
    idJenisProduk INT
) ENGINE=InnoDB;

CREATE TABLE tblcabang (
    idCabang INT PRIMARY KEY,
    kodeCabang VARCHAR(10),
    namaCabang VARCHAR(100),
    headCabang INT,
    idWilayah INT,
    idArea INT
) ENGINE=InnoDB;

CREATE TABLE tblwilayah (
    idWilayah INT PRIMARY KEY,
    kd_wilayah VARCHAR(50),
    namaWilayah VARCHAR(150)
) ENGINE=InnoDB;

CREATE TABLE tblarea (
    idArea INT PRIMARY KEY,
    namaArea VARCHAR(100)
) ENGINE=InnoDB;

CREATE TABLE trans_gadai (
    idGadai INT PRIMARY KEY,
    noSbg VARCHAR(20),
    tglJatuhTempo DATE,
    lamaPinjaman INT,
    rateFlat DOUBLE,
    nilaiPinjaman DOUBLE,
    biayaAdmin DOUBLE,
    statusAplikasi VARCHAR(50),
    idAsalJaminan INT,
    idCabang INT NOT NULL,
    idProduk INT,
    idTaksiran INT,
    idFAPG INT,
    idTujuanTransaksi INT,
    UNIQUE (noSbg),
    KEY (idProduk),
    KEY (idCabang),
    KEY (idTaksiran)
) ENGINE=InnoDB;

CREATE TABLE tblcustomer (
    idCustomer INT PRIMARY KEY,
    cif VARCHAR(25),
    namaCustomer VARCHAR(200),
    noKtp VARCHAR(20),
    tempatLahir VARCHAR(60),
    tanggalLahir DATE,
    jenisKelamin ENUM('Laki-Laki','Perempuan'),
    statusPerkawinan ENUM('Menikah','Belum Menikah','Duda & Janda'),
    rtKtp INT,
    rwKtp INT,
    alamatDomisili VARCHAR(255),
    alamatKtp VARCHAR(255),
    rtDomisili INT,
    rwDomisili INT,
    hp VARCHAR(16),
    telepon VARCHAR(16),
    noWhatsApp VARCHAR(14),
    noEmergency VARCHAR(14),
    idKelurahanKtp INT,
    idKelurahanDomisili INT,
    idPekerjaan INT,
    idSektorEkonomi INT,
    idKontakEmergency INT,
    idPekerjaanPasangan INT,
    idSumberDana INT
) ENGINE=InnoDB;

CREATE TABLE tblpekerjaan (
    idPekerjaan INT PRIMARY KEY,
    namaPekerjaan VARCHAR(250)
) ENGINE=InnoDB;

CREATE TABLE tblsumberdana (
    idSumberDana INT PRIMARY KEY,
    namaSumberDana VARCHAR(100)
) ENGINE=InnoDB;

CREATE TABLE tblkelurahan (
    idKelurahan INT PRIMARY KEY,
    namakelurahan VARCHAR(150),
    namaKecamatan VARCHAR(150),
    namaKabupaten VARCHAR(150),
    namaProvinsi VARCHAR(150),
    kodepos VARCHAR(5)
) ENGINE=InnoDB;

CREATE TABLE tblsektorekonomi (
    idSektorEkonomi INT PRIMARY KEY,
    namaSektorEkonomi VARCHAR(150)
) ENGINE=InnoDB;

CREATE TABLE tran_taksiran (
    idTaksiran INT PRIMARY KEY,
    totalTaksiran DOUBLE,
    sumBeratBersih DOUBLE,
    avgKarat DOUBLE,
    jumlahBarang INT,
    namaJaminan TEXT,
    karat VARCHAR(255),
    beratKotor TEXT,
    beratBersih VARCHAR(255)
) ENGINE=InnoDB;

CREATE TABLE trans_payment_schedule (
    idPaySchedule INT PRIMARY KEY,
    pokokAngsuran DOUBLE,
    bungaAngsuran DOUBLE,
    idGadai INT,
    tglLunas DATE,
    tglAwal DATE,
    tglJatuhTempo DATE,
    angsuranKe INT,
    KEY (idGadai, angsuranKe),
    KEY (tglJatuhTempo),
    KEY (tglLunas)
) ENGINE=InnoDB;

CREATE TABLE tblpartner (
    idPartner INT PRIMARY KEY,
    namaPartner VARCHAR(200)
) ENGINE=InnoDB;

CREATE TABLE trans_gadaijf (
    idGadai INT PRIMARY KEY,
    idJf INT,
    rateJf DOUBLE,
    porsiJf DOUBLE,
    isApprove INT
) ENGINE=InnoDB;

CREATE TABLE tblsettingjf (
    idJf INT PRIMARY KEY,
    namaPendana VARCHAR(200)
) ENGINE=InnoDB;

CREATE TABLE tran_fapg (
    idFAPG INT PRIMARY KEY,
    stleAntam DOUBLE,
    stleBuyback DOUBLE
) ENGINE=InnoDB;

CREATE TABLE tbltujuantransaksi (
    idTujuanTransaksi INT PRIMARY KEY,
    namaTujuanTransaksi VARCHAR(100)
) ENGINE=InnoDB;

CREATE TABLE tblkontak_emergency (
    id INT PRIMARY KEY,
    status_kontak VARCHAR(50)
) ENGINE=InnoDB;

CREATE TABLE trans_fundingdetail (
    idFundingDetail INT PRIMARY KEY,
    idGadai INT,
    tglUnpledging DATE,
    idFunding INT,
    KEY (idGadai),
    KEY (idFunding)
) ENGINE=InnoDB;

CREATE TABLE trans_funding (
    idFunding INT PRIMARY KEY,
    idPartner INT
) ENGINE=InnoDB;

CREATE TABLE trans_pembayarancicilan (
    idPembayaranCicilan INT PRIMARY KEY,
    idGadai INT,
    angsuranKe INT,
    tglPembayaran DATE,
    UNIQUE (idGadai, tglPembayaran, angsuranKe),
    KEY (angsuranKe)
) ENGINE=InnoDB;
