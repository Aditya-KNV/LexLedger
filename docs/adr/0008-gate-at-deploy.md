# 8. Verify signatures in the deploy script, with Kyverno as an option

Status: accepted

## Context

Unsigned images must not run, and an admission controller costs memory.

## Decision

`deploy.sh` renders the release and verifies every application image by digest before Helm applies it. A Kyverno policy repeats the check where memory and an HTTPS registry allow. Signing is offline, without a public transparency log.

## Consequences

Works on any laptop. Someone with direct cluster access can bypass the script, which only admission control prevents.
