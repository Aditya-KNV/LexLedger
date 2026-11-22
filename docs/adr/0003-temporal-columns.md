# 3. Temporal columns instead of one index per version

Status: accepted

## Context

Answers must be reproducible as of any published tag.

## Decision

Each provision row carries `valid_from` and `valid_to` version numbers; a single-row pointer names the live version.

## Consequences

Releases store only changed rows and publishing is one transaction. Every query must apply the validity filter, so it lives in one place. Only one candidate may exist at a time.
