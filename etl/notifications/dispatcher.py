"""Kirim setelah sesi transfer ditutup. Gangguan notifikasi tidak mengubah hasil ETL."""

import logging

from etl.core.config import notification_config
from etl.core.connections import connect_datamart
from etl.monitoring.notification_logs import save
from etl.notifications import email, queue, telegram
from etl.notifications.formatter import format_message, telegram_message
from etl.notifications.policy import decide

logger = logging.getLogger(__name__)


def _send(local, item, config, settings):
    send = telegram.send if config.channel == "TELEGRAM" else email.send
    uid = item["delivery_id"]
    for number in range(1, config.attempts + 1):
        queue.attempt(local, uid)
        try:
            send(settings, config, item["message"])
        except Exception as error:
            reason = type(error).__name__
            logger.warning("Pengiriman %s percobaan %s/%s gagal (%s)", uid, number,
                           config.attempts, reason)
        else:
            queue.finish(local, uid)
            logger.info("Pengiriman %s SENT", uid)
            return
    queue.finish(local, uid, reason)
    logger.error("Pengiriman %s FAILED, antrean dipertahankan", uid)


def _sync(local, settings, env):
    items = queue.unsynced(local, env)
    if not items:
        return
    with connect_datamart(settings) as db:
        with db.transaction():
            for item in items:
                save(db, dict(item))
    queue.synced(local, items)
    logger.info("Sinkronisasi %s notifikasi selesai", len(items))


def dispatch(settings, state, outcome, reason=""):
    try:
        config = notification_config(settings)
        if not config:
            logger.info("Notifikasi dinonaktifkan")
            return
        event = decide(state, outcome, config)
        formatter = telegram_message if config.channel == "TELEGRAM" else format_message
        message = formatter(state, event, reason) if event else ""
        with queue.open_queue() as local:
            uid = queue.enqueue(local, state, config, event, message, outcome in ("SUCCESS", "COMPLETE"))
            logger.info("Keputusan %s | %s", event or outcome, uid or "tanpa pesan baru")
            for item in queue.pending(local, state, config.channel):
                if queue.claim(local, item, state.uid):
                    _send(local, item, config, settings)
            _sync(local, settings, state.env)
    except Exception as error:
        logger.error("Notifikasi atau sinkronisasi tertunda (%s)", type(error).__name__)
