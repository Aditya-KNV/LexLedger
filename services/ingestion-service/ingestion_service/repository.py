"""All SQL for corpus versions, provisions and the job queue."""

import hashlib
import json
from dataclasses import dataclass
from datetime import date

from psycopg import Connection
from psycopg.types.json import Jsonb

from ingestion_service.corpus import Chunk

# Serialises version lifecycle changes (create, promote, reject).
VERSION_LOCK = 727_002

# Constant SQL fragment; every value is still passed as a bound parameter.
VISIBLE = "valid_from_seq <= %(seq)s AND (valid_to_seq IS NULL OR valid_to_seq > %(seq)s)"


class VersionConflict(Exception):
    pass


class VersionNotFound(Exception):
    pass


def idempotency_key(*parts: str | int) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


@dataclass(frozen=True)
class FileChange:
    path: str
    content: str | None  # None means the file was deleted


def current_version(conn: Connection) -> dict | None:
    return conn.execute(
        "SELECT v.* FROM current_version c JOIN corpus_versions v USING (seq)"
    ).fetchone()


def get_version(conn: Connection, tag: str, *, lock: bool = False) -> dict:
    # A live row wins over earlier rejected attempts with the same tag.
    query = (
        "SELECT * FROM corpus_versions WHERE tag = %s"
        " ORDER BY (status = 'rejected'), seq DESC LIMIT 1"
    )
    if lock:
        query += " FOR UPDATE"
    row = conn.execute(query, (tag,)).fetchone()
    if row is None:
        raise VersionNotFound(tag)
    return row


def list_versions(conn: Connection) -> list[dict]:
    return conn.execute(
        "SELECT v.*, (c.seq IS NOT NULL) AS is_current FROM corpus_versions v"
        " LEFT JOIN current_version c USING (seq) ORDER BY v.seq DESC"
    ).fetchall()


def create_candidate(
    conn: Connection,
    tag: str,
    commit_sha: str,
    as_of: date,
    base_commit: str | None,
    files: list[FileChange],
) -> tuple[dict, bool]:
    """Create a candidate version and its indexing jobs atomically.

    Repeating the same request returns the existing version, so callers can retry safely.
    """
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (VERSION_LOCK,))
        existing = conn.execute(
            "SELECT * FROM corpus_versions WHERE tag = %s AND status <> 'rejected'", (tag,)
        ).fetchone()
        if existing:
            if existing["commit_sha"] != commit_sha:
                raise VersionConflict(f"tag {tag} already exists for another commit")
            return existing, False
        pending = conn.execute(
            "SELECT tag FROM corpus_versions WHERE status = 'candidate'"
        ).fetchone()
        if pending:
            raise VersionConflict(f"candidate {pending['tag']} must be promoted or rejected first")
        current = current_version(conn)
        expected_base = current["commit_sha"] if current else None
        if base_commit != expected_base:
            raise VersionConflict(
                f"changes were computed against {base_commit}, current commit is {expected_base}"
            )
        if current and as_of < current["as_of"]:
            raise VersionConflict("asOf must not be earlier than the current version")
        version = conn.execute(
            "INSERT INTO corpus_versions (tag, commit_sha, as_of, status)"
            " VALUES (%s, %s, %s, 'candidate') RETURNING *",
            (tag, commit_sha, as_of),
        ).fetchone()
        for change in files:
            digest = hashlib.sha256((change.content or "\0deleted").encode()).hexdigest()
            enqueue(
                conn,
                version["seq"],
                "index_file",
                # The version is part of the key: a new tag may point to an older commit.
                idempotency_key("index_file", version["seq"], commit_sha, change.path, digest),
                {"path": change.path, "content": change.content},
            )
    return version, True


def enqueue(conn: Connection, seq: int, kind: str, key: str, payload: dict) -> bool:
    cursor = conn.execute(
        "INSERT INTO jobs (version_seq, kind, idempotency_key, payload)"
        " VALUES (%s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING",
        (seq, kind, key, Jsonb(payload)),
    )
    return cursor.rowcount == 1


def apply_file(conn: Connection, version: dict, path: str, chunks: list[Chunk]) -> None:
    """Bring one document at ``version`` in line with ``chunks``. Idempotent.

    Unchanged rows are left alone, changed or removed rows are closed at this version,
    and new rows are inserted together with their embedding job in the same transaction.
    """
    seq = version["seq"]
    rows = conn.execute(
        "SELECT id, provision_key, chunk_index, row_hash FROM provisions"  # noqa: S608
        f" WHERE doc_path = %(path)s AND {VISIBLE} FOR UPDATE",
        {"path": path, "seq": seq},
    ).fetchall()
    live = {(r["provision_key"], r["chunk_index"]): r for r in rows}
    wanted = {(c.provision_key, c.chunk_index): c for c in chunks}

    for key, row in live.items():
        chunk = wanted.get(key)
        if chunk is None or chunk.row_hash != row["row_hash"]:
            conn.execute("UPDATE provisions SET valid_to_seq = %s WHERE id = %s", (seq, row["id"]))

    for key, chunk in wanted.items():
        row = live.get(key)
        if row is not None and row["row_hash"] == chunk.row_hash:
            continue
        inserted = conn.execute(
            "INSERT INTO provisions (sector, doc_path, provision_key, chunk_index, instrument,"
            " title, body, content_hash, row_hash, effective_date, status, valid_from_seq)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                chunk.sector, chunk.doc_path, chunk.provision_key, chunk.chunk_index,
                chunk.instrument, chunk.title, chunk.body, chunk.content_hash, chunk.row_hash,
                chunk.effective_date, chunk.status, seq,
            ),
        ).fetchone()
        enqueue(
            conn,
            seq,
            "embed_chunk",
            idempotency_key("embed_chunk", seq, version["commit_sha"], chunk.row_hash),
            {"provision_id": inserted["id"]},
        )


def version_progress(conn: Connection, seq: int) -> dict:
    return conn.execute(
        """
        SELECT
          (SELECT count(*) FROM jobs WHERE version_seq = %(seq)s AND status = 'pending') AS pending,
          (SELECT count(*) FROM jobs WHERE version_seq = %(seq)s AND status = 'done') AS done,
          (SELECT count(*) FROM dead_jobs WHERE version_seq = %(seq)s) AS dead,
          (SELECT count(*) FROM provisions WHERE valid_from_seq = %(seq)s) AS added,
          (SELECT count(*) FROM provisions WHERE valid_to_seq = %(seq)s) AS closed
        """,
        {"seq": seq},
    ).fetchone()


def promote(conn: Connection, tag: str, recall_at_5: float, report: dict) -> dict:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (VERSION_LOCK,))
        version = get_version(conn, tag, lock=True)
        if version["status"] == "published":
            return version
        if version["status"] != "candidate":
            raise VersionConflict(f"version {tag} was rejected")
        progress = version_progress(conn, version["seq"])
        if progress["pending"] or progress["dead"]:
            raise VersionConflict(
                f"indexing incomplete: {progress['pending']} pending, {progress['dead']} dead"
            )
        missing = conn.execute(
            "SELECT count(*) AS n FROM provisions"  # noqa: S608
            f" WHERE embedding IS NULL AND {VISIBLE}",
            {"seq": version["seq"]},
        ).fetchone()["n"]
        if missing:
            raise VersionConflict(f"{missing} provisions have no embedding")
        version = conn.execute(
            "UPDATE corpus_versions SET status = 'published', recall_at_5 = %s,"
            " eval_report = %s, decided_at = now() WHERE seq = %s RETURNING *",
            (recall_at_5, Jsonb(report), version["seq"]),
        ).fetchone()
        conn.execute(
            "INSERT INTO current_version (seq) VALUES (%s)"
            " ON CONFLICT (singleton) DO UPDATE SET seq = EXCLUDED.seq",
            (version["seq"],),
        )
    return version


def reject(conn: Connection, tag: str, recall_at_5: float | None, report: dict) -> dict:
    """Roll a candidate back completely; the current version is untouched."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (VERSION_LOCK,))
        version = get_version(conn, tag, lock=True)
        if version["status"] == "rejected":
            return version
        if version["status"] != "candidate":
            raise VersionConflict(f"version {tag} is already published")
        seq = version["seq"]
        # Jobs first: this waits for any worker still holding one of them.
        conn.execute("DELETE FROM jobs WHERE version_seq = %s", (seq,))
        conn.execute("DELETE FROM provisions WHERE valid_from_seq = %s", (seq,))
        conn.execute("UPDATE provisions SET valid_to_seq = NULL WHERE valid_to_seq = %s", (seq,))
        return conn.execute(
            "UPDATE corpus_versions SET status = 'rejected', recall_at_5 = %s,"
            " eval_report = %s, decided_at = now() WHERE seq = %s RETURNING *",
            (recall_at_5, Jsonb(report), seq),
        ).fetchone()
