#!/usr/bin/env bash
# Build one service image, tagged <build number>-<git SHA>.
#   scripts/ci/build_image.sh retrieval-service
source "$(dirname "$0")/lib.sh"
require docker

service="$1"
# --pull only notices a new base image, so refresh the OS package upgrade once a day.
args=(--build-arg "OS_REFRESH=$(date -u +%F)")
if is_python "$service"; then
    dockerfile=docker/python.Dockerfile
    args+=(--build-arg "SERVICE=$service" --build-arg "MODULE=${service//-/_}")
    [[ "$service" == embedding-service ]] && args+=(--build-arg MODEL=onnx)
elif is_java "$service"; then
    dockerfile=docker/java.Dockerfile
    args+=(--build-arg "SERVICE=$service")
elif [[ "$service" == web-ui ]]; then
    dockerfile=web-ui/Dockerfile
else
    echo "unknown service: $service" >&2
    exit 2
fi

DOCKER_BUILDKIT=1 docker build --pull -f "$dockerfile" "${args[@]}" \
    --label "org.opencontainers.image.revision=$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
    -t "$(push_image "$service"):$TAG" .
