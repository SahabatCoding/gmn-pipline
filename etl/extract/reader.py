"""Baca detail transaksi secara bertahap dari satu hasil SELECT."""

def select_details(source):
    """Jalankan sekali pada batch pertama. Urutan kolom harus sesuai dengan COPY."""
    source.execute(
        """
        SELECT idGadai, noSbg, nilaiPinjaman, biayaAdmin, tglJatuhTempo
        FROM trans_gadai
        """
    )


def read_batch(source, batch_size, remaining):
    """Ambil hingga batch_size baris dan periksa jumlahnya terhadap sisa baris snapshot."""
    rows = source.fetchmany(batch_size)
    if len(rows) != min(batch_size, remaining):
        raise RuntimeError("Jumlah baris yang dibaca berbeda dari snapshot MySQL.")
    return rows
