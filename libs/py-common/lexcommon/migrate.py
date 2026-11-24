"""Forward-only SQL migrations. Run with ``python -m lexcommon.migrate``.

Safe to run concurrently and repeatedly: an advisory lock serialises runners and each
file is applied once, inside a transaction.
"""

import logging
import os
import sys
import time
from importlib import resources

import psycopg

from lexcommon.logging import configure_logging

log = logging.getLogger("lexcommon.migrate")
LOCK_ID = 727_001


def migrate(database_url: str) -> list[str]:
    applied: list[str] = []
    files = sorted(
        (f for f in resources.files("lexcommon").joinpath("migrations").iterdir()
         if f.name.endswith(".sql")),
        key=lambda f: f.name,
    )
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
            for file in files:
                if file.name in done:
                    continue
                with conn.transaction():
                    conn.execute(file.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (file.name,))
                applied.append(file.name)
                log.info("applied migration %s", file.name)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    return applied


def main() -> int:
    configure_logging("migrate")
    url = os.environ["DATABASE_URL"]
    deadline = time.monotonic() + 120
    while True:
        try:
            migrate(url)
            return 0
        except psycopg.OperationalError as exc:
            if time.monotonic() > deadline:
                log.error("database unreachable: %s", exc)
                return 1
            log.info("waiting for database")
            time.sleep(3)


if __name__ == "__main__":
    sys.exit(main())
