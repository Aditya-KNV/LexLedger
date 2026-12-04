def reset(pool):
    """Empty every table in the disposable test database."""
    with pool.connection() as conn:
        conn.execute(
            "TRUNCATE current_version, provisions, embedding_cache, jobs, dead_jobs,"
            " challenges, receipts, audit_log, corpus_versions RESTART IDENTITY CASCADE"
        )
