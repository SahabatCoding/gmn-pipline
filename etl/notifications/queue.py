"""Antrean SQLite lokal. Transaksi singkat menjaga klaim antarproses pada host yang sama."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import time
from uuid import uuid4

from etl.core.logger import now
from etl.notifications.policy import incident_key, incident_scope

DIRECTORY = Path(__file__).resolve().parents[2] / "data" / "notification_queue"


@contextmanager
def open_queue():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DIRECTORY / "queue.sqlite3", timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
            delivery_id TEXT PRIMARY KEY, monitoring_id INTEGER, execution_id TEXT,
            incident_key TEXT, scope TEXT, environment TEXT, channel TEXT, severity TEXT,
            event_type TEXT, message TEXT, status TEXT DEFAULT 'PENDING',
            attempt_count INTEGER DEFAULT 0, error_message TEXT, sent_at TEXT, created_at TEXT,
            sent_epoch REAL, claimed INTEGER DEFAULT 0, resolved INTEGER DEFAULT 0,
            dirty INTEGER DEFAULT 1, revision INTEGER DEFAULT 0, last_execution TEXT
        )""")
        yield db


def enqueue(db, state, config, event, message, recovered):
    scope = incident_scope(state)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if recovered:
            db.execute("""UPDATE deliveries SET resolved=1 WHERE scope=? AND severity='CRITICAL'
                          AND claimed=0 AND resolved=0""", (scope,))
        if not event:
            return None
        key = incident_key(state, event)
        duplicate = db.execute(
            """SELECT 1 FROM deliveries WHERE incident_key=? AND channel=? AND resolved=0
               AND (status <> 'SENT' OR sent_epoch > ? OR execution_id=?)""",
            (key, config.channel, time() - config.cooldown, state.uid),
        ).fetchone()
        if duplicate:
            return None
        uid = str(uuid4())
        db.execute(
            """INSERT INTO deliveries
               (delivery_id,monitoring_id,execution_id,incident_key,scope,environment,
                channel,severity,event_type,message,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, state.monitoring, state.uid, key, scope, state.env, config.channel,
             "INFO" if event in ("RECOVERED", "SUCCESS") else "CRITICAL",
             event, message, now().isoformat()),
        )
        return uid


def pending(db, state, channel):
    return db.execute(
        """SELECT * FROM deliveries WHERE environment=? AND channel=? AND status <> 'SENT'
           AND claimed=0 AND resolved=0 AND last_execution IS NOT ? ORDER BY created_at""",
        (state.env, channel, state.uid),
    ).fetchall()


def claim(db, item, execution):
    # Jika proses mati setelah klaim, jangan menebak apakah PIC menerima pesan.
    with db:
        return db.execute(
            """UPDATE deliveries SET claimed=1, last_execution=?, status='PENDING',
                      error_message='Hasil pengiriman belum terkonfirmasi', dirty=1, revision=revision+1
               WHERE delivery_id=? AND claimed=0 AND resolved=0 AND status <> 'SENT'
                 AND revision=?""", (execution, item["delivery_id"], item["revision"]),
        ).rowcount == 1


def attempt(db, uid):
    with db:
        db.execute("""UPDATE deliveries SET attempt_count=attempt_count+1, dirty=1,
                      revision=revision+1 WHERE delivery_id=?""", (uid,))


def finish(db, uid, error=None):
    with db:
        db.execute("""UPDATE deliveries SET status=?, error_message=?, sent_at=?, sent_epoch=?,
                      claimed=0, dirty=1, revision=revision+1 WHERE delivery_id=?""",
                   ("FAILED" if error else "SENT", error, None if error else now().isoformat(),
                    None if error else time(), uid))


def unsynced(db, env):
    return db.execute("SELECT * FROM deliveries WHERE environment=? AND dirty=1", (env,)).fetchall()


def synced(db, items):
    with db:
        db.executemany("UPDATE deliveries SET dirty=0 WHERE delivery_id=? AND revision=?",
                       [(item["delivery_id"], item["revision"]) for item in items])
