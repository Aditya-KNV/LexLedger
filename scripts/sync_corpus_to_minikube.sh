#!/usr/bin/env bash
# Copy the corpus repository (including tags and anchors) into the minikube node, where
# review-audit mounts it read-only to verify receipts. Needs the docker driver.
set -euo pipefail
repo="${1:-.corpus-repo}"
node="${MINIKUBE_NODE:-minikube}"
target=/data/lexledger-corpus

[[ -d "$repo/.git" ]] || { echo "$repo is not a Git repository" >&2; exit 1; }
docker exec "$node" mkdir -p "$target"
tar -C "$repo" -cf - . | docker exec -i "$node" tar -C "$target" --no-same-owner -xf -
docker exec "$node" chmod -R a+rX "$target"
echo "corpus repository synced to $node:$target"
