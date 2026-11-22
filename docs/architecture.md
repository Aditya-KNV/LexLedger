# Architecture

```mermaid
flowchart TB
    UI[web-ui<br/>Nginx] --> GW[gateway-auth<br/>JWT, roles, rate limit]
    GW --> OR[orchestrator-verifier<br/>answer, claim check]
    GW --> RA[review-audit<br/>receipts, audit chain, review]
    OR --> RT[retrieval-service<br/>hybrid search as of a version]
    OR -- receipt --> RA
    RT --> EM[embedding-service<br/>ONNX model]
    CR[(corpus repo)] --> J[Jenkins<br/>diff, gate] -- via gateway --> IN[ingestion-service<br/>parse, chunk, job queue]
    IN --> EM
    CR -. verify .-> RA
    IN & RT & RA --> PG[(PostgreSQL + pgvector)]
```

Jenkins reaches ingestion through the gateway with the `pipeline` role, so the gateway is
the only entry point for queries and releases alike.

## Query path

1. The gateway checks the token and rate limit, drops client identity headers and sets its
   own.
2. The orchestrator asks retrieval for passages at the current or requested version.
3. Retrieval runs keyword and vector search under one filter (sector, version validity,
   effective date, not repealed) and merges them by reciprocal rank fusion.
4. The orchestrator builds claims, drops any that the cited passage does not support, and
   has review-audit sign a receipt. **No receipt, no answer.**

## Release path

1. `corpus_release.py` diffs the live version's commit against the new tag.
2. Ingestion creates a candidate version and one job per changed file in one transaction.
3. The worker claims jobs with `FOR UPDATE SKIP LOCKED`. Changed provisions close the old
   row and insert a new one with its embedding job, atomically.
4. The gate queries the candidate (visible only to the pipeline).
5. Pass: the single-row `current_version` pointer moves. Fail: the candidate's rows are
   rolled back and the tag is marked rejected.

## Temporal model

A provision row is visible at version `V` when `valid_from <= V < valid_to`. Unchanged
text keeps its row across releases, so a release stores only what changed and querying the
past is a filter rather than a second index.

## Receipts

The signed text records the question, answer, corpus tag and commit, cited chunk IDs with
content hashes, a prompt hash and the verdict of each claim. Verification checks:

| Check | Detects |
|---|---|
| `signature` | an edited receipt |
| `auditChain` | any edited, removed or reordered log entry |
| `auditEntry` | a receipt that the log does not record |
| `storedPassages` | provisions altered in the database |
| `corpusSource` | cited text that is not in Git at that tag |
| `anchors` | a chain rewritten wholesale after a head was recorded in Git |

## Capacity

A 384-dimension float32 vector is 1,536 bytes: 50,000 chunks are about 77 MB of raw
vectors, comfortable for one instance, so search is exact (no approximate index to tune).
Partitioning by sector, then an HNSW index, would be the next steps when exact scans stop
meeting the 300 ms retrieval target.

## Measured on the development laptop

Docker Compose, 7.7 GB RAM, bundled corpus (about 25 chunks), sequential requests:

| Measure | p95 | Target |
|---|---|---|
| Retrieval (`/v1/search`) | about 0.1 s | 0.3 s |
| End to end (`/api/v1/ask`) | about 0.2 s | 2 s |

Idle-to-light memory use was roughly 190 MiB for each Spring Boot service and the
embedding service, 40 to 65 MiB for the other Python services and 90 MiB for PostgreSQL.
Re-measure on the cluster before quoting minimum specifications.
