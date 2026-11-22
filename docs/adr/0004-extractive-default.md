# 4. Offline extractive answers as the default

Status: accepted

## Context

The demonstration must work without internet or paid services, and the correctness gate needs repeatable output.

## Decision

Quote the best matching sentences. A hosted model is optional, behind a timeout and circuit breaker that fall back to extraction.

## Consequences

Deterministic and free, with no invented text. Answers are less fluent and cannot combine facts.
