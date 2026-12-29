-- MySQL | Diagnosis outstanding gadai | Issue #43
-- Pilih database sumber dan jalankan SET sekali di sesi yang sama dengan SELECT.
-- Ganti tanggal dengan tanggal posisi laporan. Pilih tanggal lampau untuk kasus 2.
-- Hanya variabel sesi dan SELECT. Tidak ada perubahan data atau struktur.
-- Jalankan satu SELECT per pemeriksaan. Coba EXPLAIN sebelum SELECT.
-- Untuk uji kecil, aktifkan baris AND s.idGadai BETWEEN pada tiap query
-- dan sesuaikan rentangnya. LIMIT 50 membatasi keluaran, bukan biaya GROUP BY.
-- Setiap hasil mewakili satu baris jadwal, bukan saldo final per gadai.
-- Cakupan mengikuti INNER JOIN dan filter outstanding asli untuk produk jenis 2.
-- LEFT JOIN lain dengan maksimal satu pasangan tidak memengaruhi jumlah baris.
-- Angka selisih mengisolasi satu mekanisme sebelum ROUND per gadai.
-- Jangan jumlahkan ketiga selisih. Jadwal yang sama bisa muncul di beberapa kasus.
SET @tanggalNext := '2026-12-27';

-- 1. Apakah detail pendanaan aktif melipatgandakan pokok jadwal terbuka?
-- Dua detail dengan idFunding sama pun dapat menggandakan kontribusi.
SELECT s.idGadai, s.idPaySchedule, s.angsuranKe,
       COUNT(*) AS jumlah_detail_aktif,
       COUNT(DISTINCT f.idFunding) AS jumlah_id_funding_berbeda,
       s.pokokAngsuran AS pokok_sekali,
       SUM(s.pokokAngsuran) AS pokok_setelah_join,
       SUM(s.pokokAngsuran) - s.pokokAngsuran AS selisih_pokok
FROM trans_payment_schedule s
JOIN trans_payctrl p ON p.idGadai = s.idGadai
JOIN trans_gadai g ON g.idGadai = p.idGadai
JOIN tblproduk pr ON pr.idProduk = g.idProduk
JOIN tblcabang o ON o.idCabang = g.idCabang
JOIN tblcabang b ON b.idCabang = o.headCabang
JOIN tblwilayah w ON w.idWilayah = o.idWilayah
JOIN tblarea a ON a.idArea = o.idArea
JOIN tblcustomer n ON n.idCustomer = p.idCustomer
JOIN tran_taksiran t ON t.idTaksiran = g.idTaksiran
JOIN trans_fundingdetail f ON f.idGadai = g.idGadai AND f.tglUnpledging IS NULL
WHERE pr.idJenisProduk = 2
  AND p.statusPinjaman <> 'WO'
  AND p.tanggalPencairan <= @tanggalNext
  AND (p.tanggalPelunasan IS NULL OR p.tanggalPelunasan > @tanggalNext)
  -- AND s.idGadai BETWEEN 100000 AND 109999
  AND (s.tglLunas IS NULL OR s.tglLunas > @tanggalNext)
GROUP BY s.idGadai, s.idPaySchedule, s.angsuranKe, s.pokokAngsuran
HAVING COUNT(*) > 1
LIMIT 50;

-- 2. Apakah jadwal terbuka pada D juga masuk TCicilan karena lunas setelah D?
-- Syarat tglLunas > D menjamin jadwal masuk ke SUM luar.
-- JOIN ke pembayaran membuktikan jadwal itu juga masuk TCicilan.
-- Hitung tumpang tindih sekali saja. Pengulangan di TCicilan diperiksa di nomor 3.
SELECT s.idGadai, s.idPaySchedule, s.angsuranKe,
       s.tglLunas, s.tglJatuhTempo,
       COUNT(*) AS jumlah_pembayaran_cocok,
       s.pokokAngsuran AS pokok_jadwal_terbuka,
       s.pokokAngsuran AS pokok_tumpang_tindih
FROM trans_payment_schedule s
JOIN trans_payctrl p ON p.idGadai = s.idGadai
JOIN trans_gadai g ON g.idGadai = p.idGadai
JOIN tblproduk pr ON pr.idProduk = g.idProduk
JOIN tblcabang o ON o.idCabang = g.idCabang
JOIN tblcabang b ON b.idCabang = o.headCabang
JOIN tblwilayah w ON w.idWilayah = o.idWilayah
JOIN tblarea a ON a.idArea = o.idArea
JOIN tblcustomer n ON n.idCustomer = p.idCustomer
JOIN tran_taksiran t ON t.idTaksiran = g.idTaksiran
JOIN trans_pembayarancicilan c
  ON c.idGadai = s.idGadai AND c.angsuranKe = s.angsuranKe
WHERE pr.idJenisProduk = 2
  AND p.statusPinjaman <> 'WO'
  AND p.tanggalPencairan <= @tanggalNext
  AND (p.tanggalPelunasan IS NULL OR p.tanggalPelunasan > @tanggalNext)
  -- AND s.idGadai BETWEEN 100000 AND 109999
  AND s.tglJatuhTempo > @tanggalNext
  AND s.tglJatuhTempo > s.tglLunas
  AND s.tglLunas > @tanggalNext
GROUP BY s.idGadai, s.idPaySchedule, s.angsuranKe, s.pokokAngsuran,
         s.tglLunas, s.tglJatuhTempo
LIMIT 50;

-- 3. Apakah beberapa pembayaran menggandakan satu baris jadwal di TCicilan?
-- Query asli tidak membatasi tanggal pembayaran C. Pertahankan kondisi itu.
-- Selisih di sini membandingkan kontribusi jadwal dengan satu kali pengakuan.
-- Ini tidak mengukur nominal aktual yang dibayar oleh nasabah.
SELECT s.idGadai, s.idPaySchedule, s.angsuranKe, s.tglLunas,
       COUNT(*) AS jumlah_pembayaran_cocok,
       MIN(c.tglPembayaran) AS pembayaran_pertama,
       MAX(c.tglPembayaran) AS pembayaran_terakhir,
       s.pokokAngsuran AS pokok_sekali,
       SUM(s.pokokAngsuran) AS pokok_di_tcicilan,
       SUM(s.pokokAngsuran) - s.pokokAngsuran AS selisih_pokok
FROM trans_payment_schedule s
JOIN trans_payctrl p ON p.idGadai = s.idGadai
JOIN trans_gadai g ON g.idGadai = p.idGadai
JOIN tblproduk pr ON pr.idProduk = g.idProduk
JOIN tblcabang o ON o.idCabang = g.idCabang
JOIN tblcabang b ON b.idCabang = o.headCabang
JOIN tblwilayah w ON w.idWilayah = o.idWilayah
JOIN tblarea a ON a.idArea = o.idArea
JOIN tblcustomer n ON n.idCustomer = p.idCustomer
JOIN tran_taksiran t ON t.idTaksiran = g.idTaksiran
JOIN trans_pembayarancicilan c
  ON c.idGadai = s.idGadai AND c.angsuranKe = s.angsuranKe
WHERE pr.idJenisProduk = 2
  AND p.statusPinjaman <> 'WO'
  AND p.tanggalPencairan <= @tanggalNext
  AND (p.tanggalPelunasan IS NULL OR p.tanggalPelunasan > @tanggalNext)
  -- AND s.idGadai BETWEEN 100000 AND 109999
  AND s.tglJatuhTempo > @tanggalNext
  AND s.tglJatuhTempo > s.tglLunas
GROUP BY s.idGadai, s.idPaySchedule, s.angsuranKe, s.pokokAngsuran, s.tglLunas
HAVING COUNT(*) > 1
LIMIT 50;
