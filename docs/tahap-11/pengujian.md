# Bukti pengujian tahap 11 · 29 Desember 2026

[Analisis](outstanding.md) · [Mapping](mapping.md) · [Issue #43](https://github.com/SahabatCoding/gmn-pipline/issues/43)

## Batas pemeriksaan

Isi issue GitHub dicocokkan dengan `issue.md`. Sesuai izin pengguna, akses MySQL produksi hanya membaca struktur kolom dan indeks. Sesi memakai `START TRANSACTION READ ONLY` dan diakhiri rollback. Berikut bentuk kedua pemeriksaan dengan parameter daftar 22 tabel dari issue.

```sql
SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (<parameter tabel>);

SELECT TABLE_NAME, INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME, SUB_PART
FROM information_schema.STATISTICS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (<parameter tabel>);
```

Pengujian berikutnya memakai SQLite di memori tanpa koneksi jaringan, dengan CTE sintetis untuk 22 tabel. Tanggal D mengikuti contoh SQL. IF diganti iif, operator && diganti AND, tab dan tanggal diikat secara eksplisit, DATEDIFF diimplementasikan untuk DATE. Perilaku desimal, mode SQL, kolasi dan metadata driver MySQL tidak dapat disimpulkan dari SQLite. Tidak ada data bisnis yang dibaca atau disimpan.

## Validasi transfer dengan pokokAwal

Keputusan tahap 11 menggunakan `COUNT(*)` dan `SUM(pokokAwal)` setelah pengelompokan. Dalam simulasi lokal, pinjaman awal bernilai 1.000. Uji satu gadai pada kondisi normal, dua pendanaan aktif, pelunasan pada D, pelunasan D+1, pembayaran berulang dan tanpa jadwal. Setiap kondisi harus menghasilkan (1, 1.000). Jika gadai lunas tepat D, harapkan (0, NULL). Blok Python di bawah memeriksa kedua hasil ini secara terpisah dari perhitungan saldo.

**Hasil lokal PASS.** Blok Python dijalankan dengan SQLite di memori. Keenam kondisi menghasilkan COUNT 1 dan SUM 1.000. Gadai yang lunas tepat D menghasilkan COUNT 0 dan SUM NULL. Perbandingan MySQL dan PostgreSQL pada data yang sama belum dijalankan. Verifikasi presisi DOUBLE dan konversi desimal tetap memerlukan lingkungan uji.

## Pemeriksaan manual produksi

Pengguna menjalankan [tiga query diagnostik](../../sql/cek_outstanding_gadai.sql) secara manual. Pemeriksaan 1 dan 3 tidak menemukan pasangan berulang dalam cakupan yang diperiksa. Pemeriksaan 2 menunjukkan empat jadwal yang masuk ke jadwal terbuka sekaligus TCicilan. Jumlah pokok yang tumpang tindih pada empat contoh adalah Rp3.724.552,70. Tanggal posisi aktual dan selisih saldo akhir per gadai belum dikonfirmasi.

Pemilik aturan bisnis perlu meninjau temuan tersebut. Rumus production dipertahankan. Hasil manual ini terpisah dari simulasi dan status validasi transfer.

## Hasil analisis struktur dan saldo sebelumnya

SUM dalam tabel berikut mengacu pada `saldoPokokReal` dalam simulasi bisnis. Status FAIL menunjukkan selisih terhadap perhitungan kontrol sintetis. Ringkasan ini tidak menilai keberhasilan transfer `pokokAwal`.

| Lingkungan dan kondisi | Harapan | Aktual | Status |
| --- | --- | --- | --- |
| Struktur MySQL dan referensi SQL | Seluruh tabel dan kolom tersedia | 22 tabel, 114 referensi fisik ditemukan | PASS |
| SQLite, struktur SELECT | 77 alias unik sesuai mapping, ID tambahan di awal versi diagnostik | 77 alias cocok berurutan, versi diagnostik 78 | PASS |
| Cair D, pelunasan NULL atau D+1 | 1 gadai, saldo 100 + 200 | COUNT 1, SUM 300 | PASS |
| Lunas D, cair D+1, status WO atau NULL, diuji terpisah | Setiap kasus kosong | COUNT 0, SUM NULL | PASS |
| Dua jadwal, satu pendanaan, titipan 15 tanpa TCicilan | Dua pasangan, titipan 15 tidak menambah saldo | 2 sebelum GROUP BY, 1 sesudahnya, saldo 300 | PASS |
| Dua jadwal, dua detail pendanaan aktif | 1 gadai, SUM 300 | 4 pasangan, COUNT 1, SUM 600, kelebihan 300 | FAIL |
| Tambahan 40 lunas D sebelum jatuh tempo | 300 + 40 sekali | COUNT 1, SUM 340 | PASS |
| Tambahan 40 lunas D+1 sebelum jatuh tempo | 300 + 40 pada jadwal terbuka saja | COUNT 1, SUM 380, kelebihan 40 | FAIL |
| Tambahan 40 lunas D, dua pasangan pembayaran untuk angsuran yang sama | Kontribusi angsuran 40 sekali | COUNT 1, SUM 380, kelebihan 40 | FAIL |
| Tanpa jadwal, produk jenis 2 | 1 baris, SUM NULL menurut SQL | COUNT 1, SUM NULL | PASS |
| SBG NULL, kode 001, HP 00123, alamat panjang dan kelurahan kosong | NULL diterima, nol awal utuh, alamat dibersihkan | NULL, 001, 00123, 252 karakter setelah fallback, kode pos NULL | PASS |
| Taksiran 0 dan jatuh tempo D+1 | LTV NULL di SQLite, OVD negatif | NULL dan −1 | PASS |
| Penjumlahan floating point 10¹⁶ + 0,01 | Pertahankan 0,01 | Hasil 10¹⁶, pecahan hilang pada simulasi | FAIL |
| MySQL uji, noSbg berulang dan perbandingan kolasi | Periksa duplikasi dan constraint per tanggal | Hanya indeks unik nullable yang terkonfirmasi. Tidak ada lingkungan uji MySQL | SKIPPED |
| MySQL uji, versi, mode, zona, EXPLAIN, LIMIT 0, SELECT terbatas | Pastikan kompatibilitas dan tipe hasil | Akses produksi terbatas pada struktur. Tidak ada MySQL uji yang dikonfigurasi | SKIPPED |
| MySQL uji, tanggal kosong, jam siang, pembagian nol dan peringatan | Catat konversi, NULL dan warning aktual | Kolom tanggal bertipe DATE. Pengujian perilaku server memerlukan MySQL uji | SKIPPED |

**Ringkasan** — 9 PASS, 4 FAIL, 3 SKIPPED. Tiga kegagalan terkait saldo dan satu terkait batas presisi. Tidak ada transfer atau penulisan, sehingga tidak ada data testing untuk dibersihkan. pytest integrasi tidak dijalankan karena konfigurasi mengarah ke produksi.

## Cara mengulang simulasi lokal

Gunakan body asli issue #43 sebagai `issue.md` di direktori kerja terpisah. Jalankan blok Python ini dengan Python 3.9+ dan SQLite yang mendukung iif. Kode hanya membaca Markdown. Angka 1 dipakai untuk kunci sintetis yang tidak diatur khusus. Dua baris pembayaran mewakili tanggal pembayaran berbeda yang tidak dilibatkan dalam JOIN. Periksa empat hasil yang dicetak terhadap tabel di atas. Assertion memeriksa bentuk keluaran dan perilaku simulasi, termasuk reproduksi hilangnya presisi.

```python
from pathlib import Path
import re, sqlite3
from datetime import date

raw = Path("issue.md").read_text(encoding="utf-8").split("```sql\n")[1].split("\n```")[0]
sql = raw[raw.index("SELECT"):].rstrip(";").replace("&&", " AND ").replace("@tanggalNext", ":d").replace(r"'\t'", "char(9)")
sql = re.sub(r"\bIF\(", "iif(", sql)
aliases = dict(cabang="tblcabang", domisili="tblkelurahan", pekerjaanPasangan="tblpekerjaan",
    sumberdana="tblsumberdana", emergency="tblkontak_emergency", S="trans_payment_schedule",
    C="trans_pembayarancicilan", P="trans_payctrl", TCicilan="trans_payment_schedule")
cols = {"tblcustomer": {"alamatKtp"}}
for a, b in re.findall(r"(\w+)\.(\w+)", sql):
    cols.setdefault(aliases.get(a,a),set()).add(b)
db = sqlite3.connect(":memory:")
db.create_function("DATEDIFF",2,lambda x,y: (date.fromisoformat(x)-date.fromisoformat(y)).days if x and y else None)
d = "2026-12-27"
later = "2026-12-28"
due = "2027-01-10"

def run(funds=1, paid=None, copies=1, diagnostic=False, amounts=(100,200), sbg="001", **changes):
    tables = {t:[{}] for t in cols}
    tables["trans_payctrl"] = [dict(statusPinjaman="Aktif", tanggalPencairan=d,
        tanggalPelunasan=None, tanggalJtCicilan=later, titipan=15) | changes]
    tables["tblproduk"] = [dict(idJenisProduk=2)]
    tables["trans_gadai"] = [dict(noSbg=sbg, nilaiPinjaman=1000)]
    tables["tblcustomer"] = [dict(alamatKtp="a;|\t"+"x"*250, alamatDomisili="", hp="00123")]
    tables["tran_taksiran"] = [dict(totalTaksiran=0)]
    tables["tblarea"] = [dict(namaArea=None)]
    tables["tblkelurahan"] = []
    tables["trans_payment_schedule"] = [dict(angsuranKe=i, tglLunas=None,
        pokokAngsuran=v, tglJatuhTempo=due) for i,v in enumerate(amounts,1)]
    if paid:
        tables["trans_payment_schedule"].append(dict(angsuranKe=3,tglLunas=paid,
            tglJatuhTempo=due,pokokAngsuran=40))
    tables["trans_pembayarancicilan"] = [dict(angsuranKe=3)]*copies
    tables["trans_fundingdetail"] = [dict(tglUnpledging=None,idFunding=i+1) for i in range(funds)]
    parts, params = [], {"d":d}
    for t, fields in cols.items():
        rows = []
        for row in tables[t]:
            vals = []
            for f in sorted(fields):
                key = "p"+str(len(params))
                params[key] = row.get(f,1)
                vals.append(":"+key)
            rows.append("("+",".join(vals)+")")
        body = "VALUES "+",".join(rows) if rows else "SELECT "+",".join(["NULL"]*len(fields))+" WHERE 0"
        parts.append(t+"("+",".join(sorted(fields))+") AS ("+body+")")
    prefix = "WITH "+",".join(parts)+" "
    query = sql.replace("SELECT", "SELECT trans_payctrl.idGadai AS idGadai,",1) if diagnostic else sql
    cur = db.execute(prefix+query,params)
    names = [v[0] for v in cur.description]
    result = [dict(zip(names,row)) for row in cur]
    transfer = db.execute(prefix+"SELECT COUNT(*),SUM(pokokAwal) FROM ("+query+")",params).fetchone()
    if not changes and not diagnostic:
        assert transfer == (1,1000)
    if changes.get("tanggalPelunasan") == d:
        assert transfer == (0,None)
    # Pertahankan pengukuran saldo untuk mereproduksi temuan bisnis awal.
    total = db.execute(prefix+"SELECT COUNT(*),SUM(saldoPokokReal) FROM ("+query+")",params).fetchone()
    pre = db.execute(prefix+"SELECT COUNT(*) FROM trans_payctrl"+query.split("FROM trans_payctrl",1)[1].rsplit("GROUP BY",1)[0],params).fetchone()
    return names,result,total,pre[0]

names,rows,total,pre = run()
assert pre==2 and run(funds=2)[3]==4
assert run(sbg=None)[1][0]["noSbg"] is None
assert run(amounts=())[2]==(1,None)
assert run(amounts=(10000000000000000.0,0.01))[2][1]==10000000000000000.0
assert len(names)==len(set(names))==77 and len(cols)==22
r = rows[0]
assert (r["noSbg"],r["noHp"],r["ovd"],r["ltv"],r["kodepos"])==("001","00123",-1,None,None)
assert r["alamatDomisili"]=="a "+"x"*250 and r["titipanPokok"]==15
assert total==(1,300) and run(tanggalPelunasan=later)[2]==total
for case in [dict(tanggalPelunasan=d),dict(tanggalPencairan=later),dict(statusPinjaman="WO"),dict(statusPinjaman=None)]:
    assert run(**case)[2]==(0,None)
assert run(diagnostic=True)[0]==["idGadai"]+names
for case in [dict(funds=2),dict(paid=d),dict(paid=later),dict(paid=d,copies=2)]:
    print(case,run(**case)[2])
print(names)
db.close()
```

## Pemeriksaan yang tersisa di MySQL uji

Gunakan sesi khusus di replika uji dengan struktur setara. Catat `SELECT VERSION(), @@SESSION.sql_mode, @@SESSION.time_zone`. Tetapkan tanggal D seperti di lampiran pada sesi yang sama. Periksa EXPLAIN dan metadata SELECT dengan LIMIT 0 pada bagian terluar, lalu ulangi kasus sintetis di atas dengan data uji yang tersedia. Bandingkan tipe, panjang, skala dan NULL terhadap mapping. Catat pesan error dan peringatan tanpa data pribadi. Jangan menjalankan langkah ini dengan koneksi produksi.
