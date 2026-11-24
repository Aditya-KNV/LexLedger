"""PostgreSQL access helpers."""

from collections.abc import Sequence

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def create_pool(database_url: str, max_size: int = 5) -> ConnectionPool:
    """A lazy pool: services start even if Postgres is not up yet and report not-ready."""
    return ConnectionPool(
        database_url,
        min_size=1,
        max_size=max_size,
        timeout=10,
        kwargs={"row_factory": dict_row},
        check=ConnectionPool.check_connection,
        open=True,
    )


def schema_ready(pool: ConnectionPool) -> bool:
    with pool.connection(timeout=2) as conn:
        row = conn.execute("SELECT to_regclass('public.provisions') IS NOT NULL AS ok").fetchone()
        return bool(row["ok"])


def vector_literal(values: Sequence[float]) -> str:
    """Text form accepted by pgvector's ``::vector`` cast."""
    return "[" + ",".join(f"{v:.7g}" for v in values) + "]"
