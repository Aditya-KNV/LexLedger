#!/usr/bin/env bash
# Print the services affected between a base commit and HEAD, one per line.
# With no usable base (first build) every service is affected, and so is every service
# when the running release pulls from another registry or account: a digest exists only
# in the registry it was pushed to, so the images that were not rebuilt would be missing
# (for example after switching to Docker Hub, or falling back to the local registry).
source "$(dirname "$0")/lib.sh"

base="${1:-}"
if [[ -z "$base" ]] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
    printf '%s\n' "${ALL_SERVICES[@]}"
    exit 0
fi

if command -v helm >/dev/null; then
    deployed="$(helm get values "${RELEASE:-lexledger}" -n "${NAMESPACE:-lexledger}" -o json \
        2>/dev/null | python3 -c '
import json, sys
image = (json.load(sys.stdin) or {}).get("image") or {}
if image.get("registry") and image.get("repositoryPrefix"):
    print(image["registry"] + "/" + image["repositoryPrefix"])' 2>/dev/null || true)"
    if [[ -n "$deployed" && "$deployed" != "$PULL_REGISTRY/$IMAGE_PREFIX" ]]; then
        echo "the release pulls from $deployed, not $PULL_REGISTRY/$IMAGE_PREFIX;" \
            "rebuilding every service" >&2
        printf '%s\n' "${ALL_SERVICES[@]}"
        exit 0
    fi
fi

declare -A affected=()
while IFS= read -r path; do
    case "$path" in
        services/*) name="${path#services/}"; affected["${name%%/*}"]=1 ;;
        web-ui/*) affected[web-ui]=1 ;;
        libs/py-common/* | docker/python.Dockerfile)
            for s in "${PYTHON_SERVICES[@]}"; do affected[$s]=1; done ;;
        docker/java.Dockerfile) for s in "${JAVA_SERVICES[@]}"; do affected[$s]=1; done ;;
        .dockerignore) for s in "${ALL_SERVICES[@]}"; do affected[$s]=1; done ;;
    esac
done < <(git diff --name-only "$base" HEAD)

for s in "${ALL_SERVICES[@]}"; do
    if [[ -n "${affected[$s]:-}" ]]; then echo "$s"; fi
done
