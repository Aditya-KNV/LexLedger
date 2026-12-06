#!/usr/bin/env bash
# Print the services affected between a base commit and HEAD, one per line.
# With no usable base (first build) every service is affected.
source "$(dirname "$0")/lib.sh"

base="${1:-}"
if [[ -z "$base" ]] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
    printf '%s\n' "${ALL_SERVICES[@]}"
    exit 0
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
