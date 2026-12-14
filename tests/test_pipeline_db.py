"""Version lifecycle, queue failure handling and time-travel search against PostgreSQL."""

from datetime import date

import pytest

from embedding_service.backends import HashEmbedder
from ingestion_service import repository as repo
from ingestion_service.worker import process_one
from retrieval_service import search

pytestmark = pytest.mark.integration


class Embedder:
    def __init__(self, failures=0):
        self.failures = failures

    def embed(self, texts):
        if self.failures:
            self.failures -= 1
            raise ConnectionError("embedding service down")
        return "hash-v1", HashEmbedder().embed(texts)


def doc(title, body, effective="2024-01-01", status="active"):
    return (
        f"# Act\n\n## Section 1: {title}\nEffective: {effective}\nStatus: {status}\n\n{body}\n"
    )


def create(pool, tag, commit, base, files, as_of=date(2024, 6, 1)):
    with pool.connection() as conn:
        changes = [repo.FileChange(p, c) for p, c in files.items()]
        return repo.create_candidate(conn, tag, commit * 40, as_of, base and base * 40, changes)


def drain(pool, embedder=None, max_attempts=3):
    embedder = embedder or Embedder()
    for _ in range(200):
        if not process_one(pool, embedder, max_attempts):
            with pool.connection() as conn:
                waiting = conn.execute(
                    "UPDATE jobs SET available_at = now() WHERE status = 'pending'"
                ).rowcount
            if not waiting:
                return
    raise AssertionError("queue did not drain")


def find(pool, tag, query, sector="law"):
    with pool.connection() as conn:
        version = search.resolve_version(conn, tag, allow_candidate=True)
        vector = HashEmbedder().embed([query])[0]
        return search.hybrid_search(conn, version, query, vector, sector, 5)


def publish(pool, tag, commit, base, files, **kwargs):
    create(pool, tag, commit, base, files, **kwargs)
    drain(pool)
    with pool.connection() as conn:
        repo.promote(conn, tag, 1.0, {})


def test_time_travel_returns_the_text_of_each_version(clean_db):
    publish(clean_db, "v1", "a", None, {"law/a.md": doc("Retention", "Keep records five years.")})
    publish(clean_db, "v2", "b", "a",
            {"law/a.md": doc("Retention", "Keep records eight years.")}, as_of=date(2025, 1, 1))
    assert "five" in find(clean_db, "v1", "how long keep records")[0]["body"]
    assert "eight" in find(clean_db, "v2", "how long keep records")[0]["body"]
    assert "eight" in find(clean_db, None, "how long keep records")[0]["body"]


def test_future_dated_and_repealed_provisions_are_never_returned(clean_db):
    publish(clean_db, "v1", "a", None, {
        "law/a.md": doc("Future", "Drones need permits.", effective="2030-01-01"),
        "law/b.md": doc("Gone", "Drones were banned.", status="repealed"),
    })
    assert find(clean_db, "v1", "drones") == []


def test_sector_filter(clean_db):
    publish(clean_db, "v1", "a", None, {
        "law/a.md": doc("Capital", "Capital offences."),
        "finance/a.md": doc("Capital", "Capital ratio of nine percent."),
    })
    assert {r["sector"] for r in find(clean_db, "v1", "capital", "finance")} == {"finance"}
    assert {r["sector"] for r in find(clean_db, "v1", "capital", "all")} == {"law", "finance"}


def test_reject_restores_previous_state_and_tag_can_be_retried(clean_db):
    publish(clean_db, "v1", "a", None, {"law/a.md": doc("Fee", "The fee is ten.")})
    create(clean_db, "v2", "b", "a", {"law/a.md": doc("Fee", "The fee is a million.")})
    drain(clean_db)
    with clean_db.connection() as conn:
        repo.reject(conn, "v2", 0.0, {"reason": "bad"})
        assert repo.current_version(conn)["tag"] == "v1"
        rows = conn.execute("SELECT valid_to_seq FROM provisions").fetchall()
    assert rows == [{"valid_to_seq": None}]
    version, created = create(clean_db, "v2", "b", "a", {"law/a.md": doc("Fee", "The fee.")})
    assert created and version["status"] == "candidate"


def test_new_version_at_an_older_commit_creates_its_own_jobs(clean_db):
    old = {"law/a.md": doc("Fee", "The fee is ten.")}
    publish(clean_db, "v1", "a", None, old)
    publish(clean_db, "v2", "b", "a",
            {"law/a.md": doc("Fee", "The fee is a million.")}, as_of=date(2025, 1, 1))
    # v3 reverts to the text of v1 by tagging v1's commit again.
    version, created = create(clean_db, "v3", "a", "b", old, as_of=date(2025, 6, 1))
    assert created
    with clean_db.connection() as conn:
        jobs = conn.execute(
            "SELECT kind FROM jobs WHERE version_seq = %s", (version["seq"],)
        ).fetchall()
    assert jobs == [{"kind": "index_file"}]
    drain(clean_db)
    with clean_db.connection() as conn:
        progress = repo.version_progress(conn, version["seq"])
        assert (progress["added"], progress["closed"], progress["dead"]) == (1, 1, 0)
        assert repo.promote(conn, "v3", 1.0, {})["status"] == "published"
    assert "ten" in find(clean_db, "v3", "fee")[0]["body"]
    assert "ten" in find(clean_db, None, "fee")[0]["body"]
    assert "million" in find(clean_db, "v2", "fee")[0]["body"]


def test_creation_is_idempotent_and_guards_the_base(clean_db):
    files = {"law/a.md": doc("Fee", "The fee is ten.")}
    _, first = create(clean_db, "v1", "a", None, files)
    _, second = create(clean_db, "v1", "a", None, files)
    assert (first, second) == (True, False)
    with pytest.raises(repo.VersionConflict):
        create(clean_db, "v2", "b", None, files)  # another candidate is open
    drain(clean_db)
    with clean_db.connection() as conn:
        repo.promote(conn, "v1", 1.0, {})
    with pytest.raises(repo.VersionConflict):
        create(clean_db, "v2", "b", "c", files)  # diff computed against the wrong commit


def test_transient_failures_retry(clean_db):
    create(clean_db, "v1", "a", None, {"law/a.md": doc("Fee", "The fee is ten.")})
    drain(clean_db, Embedder(failures=2), max_attempts=5)
    with clean_db.connection() as conn:
        assert repo.promote(conn, "v1", 1.0, {})["status"] == "published"


def test_poison_file_goes_to_dead_letters_and_blocks_promotion(clean_db):
    version, _ = create(clean_db, "v1", "a", None, {"law/a.md": "not a corpus file"})
    drain(clean_db)
    with clean_db.connection() as conn:
        assert repo.version_progress(conn, version["seq"])["dead"] == 1
        with pytest.raises(repo.VersionConflict):
            repo.promote(conn, "v1", 1.0, {})


def test_candidate_is_hidden_from_ordinary_callers(clean_db):
    create(clean_db, "v1", "a", None, {"law/a.md": doc("Fee", "The fee is ten.")})
    with clean_db.connection() as conn, pytest.raises(search.UnknownVersion):
        search.resolve_version(conn, "v1", allow_candidate=False)
