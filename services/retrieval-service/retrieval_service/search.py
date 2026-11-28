"""Hybrid (keyword + vector) search over one corpus version.

The temporal, effective-date, repeal and sector rules live in one WHERE clause shared by
both searches, so neither path can return a provision the other would hide.
"""

from collections.abc import Sequence

from psycopg import Connection

from lexcommon.db import vector_literal

CANDIDATES = 20
RRF_K = 60

# Constant SQL fragment; every value is passed as a bound parameter.
FILTER = """
    valid_from_seq <= %(seq)s
    AND (valid_to_seq IS NULL OR valid_to_seq > %(seq)s)
    AND status = 'active'
    AND effective_date <= %(as_of)s
    AND sector = ANY(%(sectors)s)
"""

COLUMNS = """
    id, sector, doc_path, provision_key, chunk_index, instrument, title, body,
    content_hash, effective_date, status, valid_from_seq, valid_to_seq
"""

# Questions rarely contain every word of the answer, so match any lexeme, not all.
KEYWORD_SQL = f"""
    WITH q AS (
        SELECT replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery AS query
    )
    SELECT {COLUMNS}, 1 - (embedding <=> %(vector)s::vector) AS similarity
    FROM provisions, q
    WHERE {FILTER} AND tsv @@ q.query
    ORDER BY ts_rank_cd(tsv, q.query, 1) DESC, id
    LIMIT %(limit)s
"""  # noqa: S608

VECTOR_SQL = f"""
    SELECT {COLUMNS}, 1 - (embedding <=> %(vector)s::vector) AS similarity
    FROM provisions
    WHERE {FILTER} AND embedding IS NOT NULL
    ORDER BY embedding <=> %(vector)s::vector, id
    LIMIT %(limit)s
"""  # noqa: S608


class UnknownVersion(Exception):
    pass


def resolve_version(conn: Connection, tag: str | None, *, allow_candidate: bool) -> dict:
    if tag is None:
        row = conn.execute(
            "SELECT v.* FROM current_version c JOIN corpus_versions v USING (seq)"
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM corpus_versions WHERE tag = %s AND status = ANY(%s)",
            (tag, ["published", "candidate"] if allow_candidate else ["published"]),
        ).fetchone()
    if row is None:
        raise UnknownVersion(tag or "(no published version yet)")
    return row


def fuse(keyword_ids: Sequence[int], vector_ids: Sequence[int]) -> list[tuple[int, float]]:
    """Reciprocal rank fusion; ties break on id so results are deterministic."""
    scores: dict[int, float] = {}
    for ranking in (keyword_ids, vector_ids):
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def hybrid_search(
    conn: Connection,
    version: dict,
    query: str,
    vector: Sequence[float],
    sector: str,
    k: int,
) -> list[dict]:
    params = {
        "seq": version["seq"],
        "as_of": version["as_of"],
        "sectors": ["law", "finance"] if sector == "all" else [sector],
        "query": query,
        "vector": vector_literal(vector),
        "limit": CANDIDATES,
    }
    keyword = conn.execute(KEYWORD_SQL, params).fetchall()
    semantic = conn.execute(VECTOR_SQL, params).fetchall()
    rows = {r["id"]: r for r in (*semantic, *keyword)}
    keyword_ids = [r["id"] for r in keyword]
    ranked = fuse(keyword_ids, [r["id"] for r in semantic])[:k]
    matched = set(keyword_ids)
    return [
        {**rows[item], "score": score, "keyword_match": item in matched} for item, score in ranked
    ]
