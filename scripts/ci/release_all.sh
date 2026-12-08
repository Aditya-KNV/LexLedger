#!/usr/bin/env bash
# Build, scan, push and sign the given services (default: all). Used for the first bring-up
# and runnable by hand; Jenkins runs the same steps as separate stages.
source "$(dirname "$0")/lib.sh"

export TAG
services=("$@")
[[ ${#services[@]} -gt 0 ]] || services=("${ALL_SERVICES[@]}")
for service in "${services[@]}"; do
    bash scripts/ci/build_image.sh "$service"
    bash scripts/ci/scan_image.sh "$service"
    bash scripts/ci/push_and_sign.sh "$service"
done
