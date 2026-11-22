# 2. pgvector instead of a dedicated vector database

Status: accepted

## Context

The corpus is small and search must be filtered by sector and corpus version together with the text.

## Decision

Store vectors in PostgreSQL and search exactly (no approximate index).

## Consequences

One stateful system, consistent reads and filtering in SQL. Latency grows linearly with the corpus; partitioning or HNSW is the next step.
