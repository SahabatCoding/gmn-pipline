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


TITLES = {
    "SUCCESS": "✅ Transfer berhasil",
    "RECOVERED": "✅ Transfer pulih",
    "VALIDATION_FAILED": "🔴 Validasi gagal",
    "RETRY_EXHAUSTED": "🔴 Transfer gagal",
    "FINALIZATION_EXHAUSTED": "🔴 Finalisasi gagal",
    "DATABASE_UNAVAILABLE": "🔴 Database tidak tersedia",
    "AUTH_FAILED": "🔴 Akses database ditolak",
    "STARTUP_BLOCKED": "🟠 Transfer diblokir",
    "CLEANUP_FAILED": "🔴 Pembersihan staging gagal",
    "OUTCOME_UNKNOWN": "🟠 Transaksi belum terkonfirmasi",
    "TRANSFER_FAILED": "🔴 Transfer gagal",
}


def telegram_time(stamp):
    zone = {"+0700": "WIB", "+0800": "WITA", "+0900": "WIT"}.get(
        stamp.strftime("%z"), stamp.strftime("UTC%z"))
    months = "Jan Feb Mar Apr Mei Jun Jul Agu Sep Okt Nov Des".split()
    return f"{stamp.day} {months[stamp.month - 1]} {stamp.year} · {stamp:%H.%M} {zone}"


def telegram_message(state, event, reason="", *, test=False):
    """Simpan teks biasa agar antrean dan riwayat tetap mudah dibaca."""
    stamp = now()
    title = TITLES[event]
    lines = [f"[TES] {title}" if test else title, f"trans_gadai · {state.env}", ""]
    if reason and event not in ("SUCCESS", "RECOVERED"):
        lines.extend([reason, ""])
    if state.day != stamp.date():
        lines.append(f"Tanggal data  {state.day}")
    if event not in ("SUCCESS", "RECOVERED"):
        lines.append(f"Tahap  {state.stage}")
    if state.batch != "-":
        lines.append(f"Batch  {state.batch.replace('/', ' dari ')}")
    if state.count is not None:
        loaded = f"{state.loaded:,}".replace(",", ".")
        total = f"{state.count:,}".replace(",", ".")
        percent = f"{state.loaded / state.count:.1%}".replace(".", ",") if state.count else ""
        lines.append(f"{loaded} dari {total} baris" + (f" · {percent}" if percent else ""))
    if state.retry:
        lines.append(f"Percobaan ulang  {state.retry} kali")
    if event == "VALIDATION_FAILED" and state.difference is not None:
        lines.append(f"Selisih jumlah baris  {state.difference}")
    lines.extend(["", "Ini simulasi. Tidak perlu tindakan." if test else ACTIONS[event],
                  "", telegram_time(stamp)])
    if not test:
        if state.monitoring:
            lines.append(f"Monitoring #{state.monitoring}")
        lines.append(f"ID eksekusi  {state.uid}")
    return "\n".join(clean(line, state) for line in lines)
