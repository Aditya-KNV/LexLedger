#!/usr/bin/env bash
# Shared definitions for the pipeline scripts. Source this; do not run it.
# shellcheck disable=SC2034  # variables here are used by the scripts that source this file
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

PYTHON_SERVICES=(embedding-service ingestion-service retrieval-service orchestrator-verifier)
JAVA_SERVICES=(gateway-auth review-audit)
ALL_SERVICES=("${PYTHON_SERVICES[@]}" "${JAVA_SERVICES[@]}" web-ui)

# Where images are pushed from here, and the name the cluster pulls them by. They differ
# only for the minikube registry add-on; for Docker Hub set both to docker.io/<account>.
PUSH_REGISTRY="${PUSH_REGISTRY:-localhost:5000}"
PULL_REGISTRY="${PULL_REGISTRY:-localhost:5000}"
IMAGE_PREFIX="${IMAGE_PREFIX:-lexledger}"
TAG="${TAG:-${BUILD_NUMBER:-0}-$(git rev-parse --short=12 HEAD 2>/dev/null || echo dev)}"
REPORTS="${REPORTS:-$ROOT/reports}"
DIGESTS="${DIGESTS:-$REPORTS/digests}"
SEVERITY="HIGH,CRITICAL"

push_image() { echo "$PUSH_REGISTRY/$IMAGE_PREFIX/$1"; }
pull_image() { echo "$PULL_REGISTRY/$IMAGE_PREFIX/$1"; }

is_python() { [[ " ${PYTHON_SERVICES[*]} " == *" $1 "* ]]; }
is_java() { [[ " ${JAVA_SERVICES[*]} " == *" $1 "* ]]; }

require() {
    for tool in "$@"; do
        command -v "$tool" >/dev/null || { echo "required tool not found: $tool" >&2; exit 2; }
    done
}
