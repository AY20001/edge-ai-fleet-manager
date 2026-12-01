import argparse
import logging
import os
import time
from sqlalchemy import text
from app.database import engine, init_db, SessionLocal
from app.sheets import get_sheet_rows
from app.sync import execute_sync
from app.extra_fields import sync_extra_fields

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("fleet-sync")


def sync_once():
    init_db()
    # PostgreSQL session advisory lock prevents duplicate workers importing concurrently.
    with engine.connect() as connection:
        locked = True
        if connection.dialect.name == "postgresql":
            locked = bool(connection.execute(text("SELECT pg_try_advisory_lock(10929489)")).scalar())
        if not locked:
            logger.warning("Sync already running elsewhere; skipping")
            return
        try:
            execute_sync(SessionLocal, get_sheet_rows)
            sync_extra_fields(SessionLocal, get_sheet_rows)
        finally:
            if connection.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_unlock(10929489)"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Run one sync and exit")
    args = parser.parse_args()
    seconds = max(60, int(os.environ.get("SYNC_INTERVAL_SECONDS", "300")))
    if args.once:
        sync_once()
        return
    while True:
        try:
            sync_once()
        except Exception:
            logger.exception("Sync iteration unsuccessful; existing inventory remains intact")
        time.sleep(seconds)


if __name__ == "__main__":
    main()
