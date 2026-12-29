"""Sinkronisasi idempoten berdasarkan UUID pengiriman, di luar transaksi ETL."""


def save(db, item):
    db.execute(
        """INSERT INTO etl_monitoring.notification_logs
           (delivery_id, monitoring_id, execution_id, incident_key, channel, severity,
            event_type, message, status, attempt_count, error_message, sent_at, created_at)
           VALUES (%(delivery_id)s, %(monitoring_id)s, %(execution_id)s, %(incident_key)s,
                   %(channel)s, %(severity)s, %(event_type)s, %(message)s, %(status)s,
                   %(attempt_count)s, %(error_message)s, %(sent_at)s, %(created_at)s)
           ON CONFLICT (delivery_id) DO UPDATE SET
               status=EXCLUDED.status, attempt_count=EXCLUDED.attempt_count,
               error_message=EXCLUDED.error_message, sent_at=EXCLUDED.sent_at
           WHERE notification_logs.status <> 'SENT'
             AND (notification_logs.attempt_count < EXCLUDED.attempt_count
                  OR (notification_logs.attempt_count = EXCLUDED.attempt_count
                      AND EXCLUDED.status IN ('SENT','FAILED')))""", item,
    )
