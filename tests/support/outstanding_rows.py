from decimal import Decimal

from tests.support.outstanding_mysql import DAY, LATER, loans

CUSTOMER = "Uji Ω\tbaris\nIndonesia"
ADDRESS = "Jalan uji " * 20


def seed(connect, amounts):
    if not amounts:
        return
    with connect() as db, db.cursor() as cursor:
        loans(cursor, amounts)
        cursor.execute("UPDATE tblcustomer SET namaCustomer=%s, alamatKtp=%s, noKtp='00123'",
                       (CUSTOMER, ADDRESS))
        cursor.execute("UPDATE trans_gadai SET tglJatuhTempo=%s, rateFlat=1.25", (LATER,))
        db.commit()


def check_rows(other, batch, amounts, *, published=False):
    """Gunakan cursor server dan satu baris kontrol per ID, tanpa menumpuk hasil."""
    with other.transaction(), other.cursor(name="control_rows") as reader:
        reader.itersize = 200
        if published:
            reader.execute('SELECT * FROM bronze_promas.outstanding_gadai '
                           'WHERE as_of_date=%s AND batch_id=%s ORDER BY "idGadai"', (DAY, batch))
        else:
            reader.execute('SELECT * FROM bronze_promas.staging_outstanding_gadai ORDER BY "idGadai"')
        names = [col.name for col in reader.description]
        assert len(names) == 80
        for key, (actual, amount) in enumerate(zip(reader, amounts, strict=True), 1):
            nominal = None if amount is None else Decimal(str(amount))
            expected = dict.fromkeys(names)
            expected.update(
                batch_id=batch, as_of_date=DAY, idGadai=key, produk="A", noSbg=f"TEST{key:06d}",
                noCif="00001", namaCustomer=CUSTOMER, noKtp="00123", alamatKtp=ADDRESS,
                alamatDomisili=ADDRESS, tanggalCair=DAY, tglJatuhTempo=LATER,
                tglJatuhTempoCicilan=LATER, angsuranKe=1, ovd=-1, rateFlat=1.25,
                ltv=None if nominal is None else round(float(nominal) / 100, 2),
                pokokAwal=nominal, saldoPokok=nominal, saldoPokokReal=nominal,
                totalTaksiran=Decimal(10000), statusPinjaman="Aktif", bungaAngsuran=Decimal(0),
            )
            assert dict(zip(names, actual)) == expected
