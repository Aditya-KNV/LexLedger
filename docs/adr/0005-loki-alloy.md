# 5. Loki with Grafana Alloy for logs, instead of ELK or Promtail

Status: accepted

## Context

Elasticsearch and Kibana would take most of a laptop's memory. The proposal named Promtail, which reached end of life in March 2026.

## Decision

Run Loki in single-binary mode and collect pod logs with Grafana Alloy through the Kubernetes API.

## Consequences

Logs sit next to metrics in Grafana at low cost. Full-text analysis is weaker than ELK. If ELK is required by the course, only the collector and store change; services already log JSON to stdout.
