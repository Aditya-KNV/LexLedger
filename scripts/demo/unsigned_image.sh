#!/usr/bin/env bash
# Demonstration: push an unsigned image and try to deploy it. The deploy must refuse.
source "$(dirname "$0")/../ci/lib.sh"
require docker

repository="$(push_image web-ui)"
printf 'FROM nginxinc/nginx-unprivileged:1.29-alpine\nLABEL demo="unsigned"\n' \
    | docker build -q -t "$repository:unsigned" - >/dev/null
docker push -q "$repository:unsigned" >/dev/null
digest="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' \
    "$repository:unsigned" | grep -F "${repository#docker.io/}@" | head -n1 | cut -d@ -f2)"

if bash scripts/ci/deploy.sh --set-string "services.web-ui.digest=$digest"; then
    echo "DEMO FAILED: the unsigned image was deployed" >&2
    exit 1
fi
echo "As expected, the unsigned image was refused."
