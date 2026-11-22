# 6. A hash-chained audit log with an advisory lock

Status: accepted

## Context

Receipts must be tamper-evident, and concurrent appends must not fork the chain.

## Decision

Serialise appends with a transaction-scoped PostgreSQL advisory lock; hash each entry over its fields and the previous hash; anchor the head as a Git tag.

## Consequences

Edits are detected by walking the chain, wholesale rewrites by comparing anchors. Appends do not scale horizontally, and a database owner can still destroy the log.
