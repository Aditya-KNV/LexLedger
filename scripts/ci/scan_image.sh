#!/usr/bin/env bash
# SBOM for the built image, then fail on fixable HIGH or CRITICAL vulnerabilities.
source "$(dirname "$0")/lib.sh"
require trivy syft

service="$1"
image="$(push_image "$service"):$TAG"
mkdir -p "$REPORTS/sbom"
sbom="$REPORTS/sbom/$service.cdx.json"
syft scan "docker:$image" -q -o "cyclonedx-json=$sbom"
# Scan the SBOM itself: what is attested is what was checked, and Java archives need no
# second (about 1 GB) vulnerability database.
trivy sbom --scanners vuln --severity "$SEVERITY" --ignore-unfixed --exit-code 1 "$sbom"
