"""Kebijakan retry setelah transaksi dipastikan selesai."""

from mysql.connector import Error as MySQLError
from psycopg.errors import DeadlockDetected, SerializationFailure

SOURCE_STAGES = {"SOURCE_AGGREGATION", "EXTRACT"}
FINAL_STAGES = {"VALIDATE_BATCHES", "VALIDATION", "ATTACH_PARTITION",
                "RENAME_PARTITION", "FINALIZE_MONITORING"}


def retryable(error, stage):
    if isinstance(error, (DeadlockDetected, SerializationFailure)):
        return True
    if stage not in SOURCE_STAGES:
        return False
    if isinstance(error, MySQLError):
        return error.errno in {2002, 2003, 2006, 2013, 2055, 3024, 4033}
    return isinstance(error, (TimeoutError, ConnectionResetError, ConnectionRefusedError))
