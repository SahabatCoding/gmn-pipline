"""Pesan menggunakan data terpilih, tanpa nominal pinjaman atau exception mentah."""

from etl.core.logger import clean, now

ACTIONS = {
    "SUCCESS": "Partisi berhasil dipasang.",
    "RECOVERED": "Transfer pulih dan partisi berhasil dipasang.",
    "VALIDATION_FAILED": "Validasi gagal. Periksa batch dan staging sebelum publikasi.",
    "RETRY_EXHAUSTED": "Batas retry transfer tercapai. Periksa monitoring.",
    "FINALIZATION_EXHAUSTED": "Batas retry finalisasi tercapai. Periksa partisi dan staging.",
    "DATABASE_UNAVAILABLE": "Periksa akses dan ketersediaan database.",
    "AUTH_FAILED": "Periksa kredensial dan izin akses database.",
    "STARTUP_BLOCKED": "Periksa kepemilikan staging, monitoring, dan partisi.",
    "CLEANUP_FAILED": "Periksa staging serta status cleanup dan reservasi retry.",
    "OUTCOME_UNKNOWN": "Pastikan hasil transaksi di PostgreSQL sebelum melanjutkan.",
    "TRANSFER_FAILED": "Periksa tahap terakhir di log eksekusi.",
}


def format_message(state, event, reason):
    parts = [event, "trans_gadai", state.env, now().isoformat(timespec="seconds"),
             f"tanggal={state.day}", f"eksekusi={state.uid}", f"tahap={state.stage}",
             f"retry={state.retry}"]
    if state.monitoring:
        parts.extend([f"monitoring={state.monitoring}", f"UUID={state.batch_id}"])
    if state.batch != "-":
        parts.append(f"batch={state.batch}")
    if state.count is not None:
        parts.append(f"baris={state.loaded}/{state.count}")
    if state.difference is not None:
        parts.append(f"selisih COUNT={state.difference}")
    if reason:
        parts.append(reason)
    parts.append(ACTIONS[event])
    return clean(" | ".join(parts), state)
