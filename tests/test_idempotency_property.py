"""Property: duplicated and reordered job deliveries leave the same state as one clean run."""

from datetime import date

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from dbutil import reset
from embedding_service.backends import HashEmbedder
from ingestion_service import repository as repo
from ingestion_service.worker import handle

pytestmark = pytest.mark.integration


class Embedder:
    def embed(self, texts):
        return "hash-v1", HashEmbedder().embed(texts)


def document(*sections):
    parts = ["# Test Act"]
    for number, body in sections:
        parts.append(f"## Section {number}: Rule {number}\nEffective: 2024-01-01\n\n{body}")
    return "\n\n".join(parts) + "\n"


BASE = {
    "law/a.md": document((1, "alpha"), (2, "beta"), (3, "gamma")),
    "law/b.md": document((1, "delta")),
    "finance/c.md": document((1, "epsilon"), (2, "zeta")),
}
# Amend one section, drop one, add one, delete a file, add a file.
CHANGES = {
    "law/a.md": document((1, "alpha"), (2, "beta amended"), (4, "new rule")),
    "law/b.md": None,
    "finance/d.md": document((1, "eta")),
}


def publish_base(pool):
    with pool.connection() as conn:
        files = [repo.FileChange(p, c) for p, c in BASE.items()]
        repo.create_candidate(conn, "v1", "a" * 40, date(2024, 6, 1), None, files)
    drain(pool, order=None)
    with pool.connection() as conn:
        repo.promote(conn, "v1", 1.0, {})


def pending_jobs(pool):
    with pool.connection() as conn:
        return conn.execute("SELECT * FROM jobs WHERE status = 'pending' ORDER BY id").fetchall()


def deliver(pool, job):
    with pool.connection() as conn, conn.transaction():
        handle(conn, job, Embedder())
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = %s", (job["id"],))


def drain(pool, order):
    """Deliver every job, including follow-ups, in an order chosen by ``order``."""
    delivered = []
    queue = pending_jobs(pool)
    while queue:
        index = 0 if order is None else order.draw(st.integers(0, len(queue) - 1))
        job = queue[index]
        deliver(pool, job)
        delivered.append(job)
        if order is not None:
            for _ in range(order.draw(st.integers(0, 2), label="redeliveries")):
                again = order.draw(st.sampled_from(delivered), label="redelivered job")
                deliver(pool, again)
        queue = pending_jobs(pool)


def snapshot(pool):
    with pool.connection() as conn:
        return conn.execute(
            "SELECT doc_path, provision_key, chunk_index, row_hash, valid_from_seq,"
            " valid_to_seq, embedding::text AS embedding FROM provisions"
            " ORDER BY doc_path, provision_key, chunk_index, valid_from_seq"
        ).fetchall()


def run(pool, order):
    reset(pool)
    publish_base(pool)
    with pool.connection() as conn:
        files = [repo.FileChange(p, c) for p, c in CHANGES.items()]
        repo.create_candidate(conn, "v2", "b" * 40, date(2024, 12, 1), "a" * 40, files)
    drain(pool, order)
    return snapshot(pool)


def test_incremental_reindex_touches_only_changed_provisions(clean_db):
    rows = run(clean_db, order=None)
    state = {
        (r["doc_path"], r["provision_key"], r["valid_from_seq"]): r["valid_to_seq"] for r in rows
    }
    assert state[("law/a.md", "s1", 1)] is None  # unchanged: same row stays open
    assert state[("law/a.md", "s2", 1)] == 2 and state[("law/a.md", "s2", 2)] is None
    assert state[("law/a.md", "s3", 1)] == 2  # removed
    assert state[("law/b.md", "s1", 1)] == 2  # file deleted
    assert state[("finance/c.md", "s1", 1)] is None  # untouched file
    assert all(r["embedding"] for r in rows)


def test_duplicate_and_reordered_deliveries_converge(pool):
    expected = run(pool, order=None)

    @settings(max_examples=25, deadline=None,
              suppress_health_check=[HealthCheck.function_scoped_fixture])
    @given(st.data())
    def check(data):
        assert run(pool, order=data) == expected

    check()
