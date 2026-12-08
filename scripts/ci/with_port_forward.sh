#!/usr/bin/env bash
# Run a command against the deployed web UI through a temporary port-forward.
#   scripts/ci/with_port_forward.sh python3 scripts/smoke_test.py
source "$(dirname "$0")/lib.sh"
require kubectl curl

namespace="${NAMESPACE:-lexledger}"
port="${FORWARD_PORT:-18088}"
kubectl -n "$namespace" port-forward svc/web-ui "$port:8080" >/dev/null &
forward=$!
trap 'kill "$forward" 2>/dev/null || true' EXIT
curl -fsS --retry 30 --retry-delay 1 --retry-all-errors "http://127.0.0.1:$port/healthz" >/dev/null
LEXLEDGER_URL="http://127.0.0.1:$port" "$@"
