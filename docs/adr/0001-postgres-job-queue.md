# 1. A job queue in PostgreSQL instead of a broker

Status: accepted

## Context

Ingestion needs background work with retries. RabbitMQ or Kafka would add a service to run on a laptop and a dual write between broker and database.

## Decision

Jobs are rows claimed with `FOR UPDATE SKIP LOCKED`. A job runs inside the claiming transaction. A unique idempotency key (job kind, corpus commit, content) deduplicates delivery. Failures back off with jitter; poison or exhausted jobs move to `dead_jobs`.

## Consequences

A provision and its follow-up job are written atomically, and a crashed worker releases its job. Throughput is modest, a claimed job holds a connection, and there is no replay log.
