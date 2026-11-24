CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------- corpus versions
CREATE TABLE corpus_versions (
    seq          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tag          text        NOT NULL,
    commit_sha   text        NOT NULL,
    as_of        date        NOT NULL,
    status       text        NOT NULL CHECK (status IN ('candidate', 'published', 'rejected')),
    eval_report  jsonb,
    recall_at_5  double precision,
    created_at   timestamptz NOT NULL DEFAULT now(),
    decided_at   timestamptz
);
-- A rejected tag may be retried; a live tag is unique.
CREATE UNIQUE INDEX corpus_versions_tag ON corpus_versions (tag) WHERE status <> 'rejected';
-- Only one candidate at a time, so incremental diffs always have a single base.
CREATE UNIQUE INDEX corpus_versions_one_candidate ON corpus_versions (status)
    WHERE status = 'candidate';

-- Single-row pointer: publishing a version is one atomic update.
CREATE TABLE current_version (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    seq       integer NOT NULL REFERENCES corpus_versions (seq)
);

-- ---------------------------------------------------------------- provisions
-- A row is visible at version V when valid_from_seq <= V < valid_to_seq (NULL = open).
CREATE TABLE provisions (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sector         text    NOT NULL CHECK (sector IN ('law', 'finance')),
    doc_path       text    NOT NULL,
    provision_key  text    NOT NULL,
    chunk_index    integer NOT NULL,
    instrument     text    NOT NULL,
    title          text    NOT NULL,
    body           text    NOT NULL,
    content_hash   text    NOT NULL,
    row_hash       text    NOT NULL,
    effective_date date    NOT NULL,
    status         text    NOT NULL CHECK (status IN ('active', 'repealed')),
    valid_from_seq integer NOT NULL REFERENCES corpus_versions (seq),
    valid_to_seq   integer REFERENCES corpus_versions (seq),
    embedding      vector(384),
    tsv            tsvector GENERATED ALWAYS AS (
                       setweight(to_tsvector('english', title), 'A') ||
                       setweight(to_tsvector('english', body), 'B')) STORED,
    UNIQUE (doc_path, provision_key, chunk_index, valid_from_seq)
);
CREATE INDEX provisions_visibility ON provisions (sector, valid_from_seq, valid_to_seq);
CREATE INDEX provisions_doc ON provisions (doc_path);
CREATE INDEX provisions_tsv ON provisions USING gin (tsv);

CREATE TABLE embedding_cache (
    content_hash text        NOT NULL,
    model        text        NOT NULL,
    embedding    vector(384) NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (content_hash, model)
);

-- ---------------------------------------------------------------- job queue
CREATE TABLE jobs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_seq     integer     NOT NULL REFERENCES corpus_versions (seq),
    kind            text        NOT NULL CHECK (kind IN ('index_file', 'embed_chunk')),
    idempotency_key text        NOT NULL UNIQUE,
    payload         jsonb       NOT NULL,
    status          text        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done')),
    attempts        integer     NOT NULL DEFAULT 0,
    available_at    timestamptz NOT NULL DEFAULT now(),
    last_error      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_claim ON jobs (available_at, id) WHERE status = 'pending';
CREATE INDEX jobs_version ON jobs (version_seq);

CREATE TABLE dead_jobs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_seq     integer     NOT NULL REFERENCES corpus_versions (seq),
    kind            text        NOT NULL,
    idempotency_key text        NOT NULL,
    payload         jsonb       NOT NULL,
    attempts        integer     NOT NULL,
    last_error      text        NOT NULL,
    dead_at         timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- receipts and audit
CREATE TABLE receipts (
    id         uuid PRIMARY KEY,
    user_id    text        NOT NULL,
    payload    text        NOT NULL,  -- canonical JSON, exactly the bytes that were signed
    signature  text        NOT NULL,
    key_id     text        NOT NULL,
    audit_seq  bigint      NOT NULL,
    created_at timestamptz NOT NULL
);

CREATE TABLE audit_log (
    seq        bigint PRIMARY KEY,
    event_type text NOT NULL,
    ref_id     text NOT NULL,
    payload    text NOT NULL,
    created_at text NOT NULL,         -- ISO-8601 text so the hashed form is stored verbatim
    prev_hash  text NOT NULL,
    entry_hash text NOT NULL UNIQUE
);

CREATE TABLE challenges (
    id              uuid PRIMARY KEY,
    receipt_id      uuid        NOT NULL REFERENCES receipts (id),
    raised_by       text        NOT NULL,
    reason          text        NOT NULL,
    status          text        NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'upheld', 'dismissed')),
    decided_by      text,
    decision_note   text,
    idempotency_key text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    decided_at      timestamptz,
    UNIQUE (raised_by, idempotency_key)
);
