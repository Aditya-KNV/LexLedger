"""Database-backed job queue consumer (``FOR UPDATE SKIP LOCKED``).

A job is claimed and processed inside one transaction, so a crashed worker releases it
automatically. Failures back off exponentially with jitter; poison messages and jobs
that exhaust their attempts move to ``dead_jobs``.
"""

import logging
import random
import threading
from typing import Protocol

from psycopg import Connection
from psycopg_pool import ConnectionPool

from ingestion_service import repository as repo
from ingestion_service.corpus import CorpusError, parse_document
from lexcommon.db import vector_literal

log = logging.getLogger("ingestion.worker")

BASE_DELAY_SECONDS = 1.0
MAX_DELAY_SECONDS = 60.0


class EmbeddingClient(Protocol):
    def embed(self, texts: list[str]) -> tuple[str, list[list[float]]]: ...


def backoff_seconds(attempt: int, rand: random.Random | None = None) -> float:
    """Exponential backoff with jitter."""
    ceiling = min(MAX_DELAY_SECONDS, BASE_DELAY_SECONDS * 2 ** max(attempt - 1, 0))
    return (rand or random).uniform(ceiling / 2, ceiling)


def handle(conn: Connection, job: dict, embedder: EmbeddingClient) -> None:
    """Execute one job. Safe to run any number of times."""
    payload = job["payload"]
    version = conn.execute(
        "SELECT * FROM corpus_versions WHERE seq = %s AND status = 'candidate'",
        (job["version_seq"],),
    ).fetchone()
    if version is None:
        return  # late redelivery for a version that is already decided
    if job["kind"] == "index_file":
        content = payload["content"]
        chunks = [] if content is None else parse_document(payload["path"], content)
        repo.apply_file(conn, version, payload["path"], chunks)
    elif job["kind"] == "embed_chunk":
        _embed(conn, payload["provision_id"], embedder)
    else:
        raise CorpusError(f"unknown job kind {job['kind']}")


def _embed(conn: Connection, provision_id: int, embedder: EmbeddingClient) -> None:
    row = conn.execute(
        "SELECT title, body, content_hash FROM provisions WHERE id = %s AND embedding IS NULL",
        (provision_id,),
    ).fetchone()
    if row is None:
        return
    # Embeddings are cached by content hash; only the first copy of a text is computed.
    cached = conn.execute(
        "SELECT embedding::text AS embedding FROM embedding_cache WHERE content_hash = %s"
        " ORDER BY created_at DESC LIMIT 1",
        (row["content_hash"],),
    ).fetchone()
    if cached:
        vector = cached["embedding"]
    else:
        model, vectors = embedder.embed([f"{row['title']}\n{row['body']}"])
        vector = vector_literal(vectors[0])
        conn.execute(
            "INSERT INTO embedding_cache (content_hash, model, embedding)"
            " VALUES (%s, %s, %s::vector) ON CONFLICT DO NOTHING",
            (row["content_hash"], model, vector),
        )
    conn.execute(
        "UPDATE provisions SET embedding = %s::vector WHERE id = %s", (vector, provision_id)
    )


def process_one(pool: ConnectionPool, embedder: EmbeddingClient, max_attempts: int) -> bool:
    """Claim and run the next due job. Returns False when the queue is idle."""
    with pool.connection() as conn, conn.transaction():
        job = conn.execute(
            "SELECT * FROM jobs WHERE status = 'pending' AND available_at <= clock_timestamp()"
            " ORDER BY available_at, id FOR UPDATE SKIP LOCKED LIMIT 1"
        ).fetchone()
        if job is None:
            return False
        try:
            with conn.transaction():  # savepoint: a failure keeps the claim, drops the work
                handle(conn, job, embedder)
        except Exception as exc:
            _record_failure(conn, job, exc, max_attempts)
        else:
            conn.execute(
                "UPDATE jobs SET status = 'done', attempts = attempts + 1, last_error = NULL,"
                " updated_at = now() WHERE id = %s",
                (job["id"],),
            )
    return True


def _record_failure(conn: Connection, job: dict, exc: Exception, max_attempts: int) -> None:
    attempts = job["attempts"] + 1
    error = f"{type(exc).__name__}: {exc}"[:2000]
    poison = isinstance(exc, CorpusError)
    if poison or attempts >= max_attempts:
        log.error(
            "job %s (%s) is dead after %s attempts: %s", job["id"], job["kind"], attempts, error
        )
        conn.execute(
            "INSERT INTO dead_jobs (version_seq, kind, idempotency_key, payload, attempts,"
            " last_error) SELECT version_seq, kind, idempotency_key, payload, %s, %s"
            " FROM jobs WHERE id = %s",
            (attempts, error, job["id"]),
        )
        conn.execute("DELETE FROM jobs WHERE id = %s", (job["id"],))
        return
    delay = backoff_seconds(attempts)
    log.warning(
        "job %s failed (attempt %s), retrying in %.1fs: %s", job["id"], attempts, delay, error
    )
    conn.execute(
        "UPDATE jobs SET attempts = %s, last_error = %s, updated_at = now(),"
        " available_at = clock_timestamp() + make_interval(secs => %s) WHERE id = %s",
        (attempts, error, delay, job["id"]),
    )


class Worker(threading.Thread):
    def __init__(
        self,
        pool: ConnectionPool,
        embedder: EmbeddingClient,
        max_attempts: int,
        idle_seconds: float = 0.5,
    ) -> None:
        super().__init__(name="job-worker", daemon=True)
        self.pool = pool
        self.embedder = embedder
        self.max_attempts = max_attempts
        self.idle_seconds = idle_seconds
        self._stop_requested = threading.Event()

    def run(self) -> None:
        while not self._stop_requested.is_set():
            try:
                busy = process_one(self.pool, self.embedder, self.max_attempts)
            except Exception:
                log.warning("queue unavailable", exc_info=True)
                self._stop_requested.wait(5)
                continue
            if not busy:
                self._stop_requested.wait(self.idle_seconds)

    def stop(self) -> None:
        self._stop_requested.set()
        self.join(timeout=15)
