#!/usr/bin/env bash
# Push one image, sign it by digest with Cosign, attach its SBOM, and record the digest.
# Needs COSIGN_KEY (path to the private key) and COSIGN_PASSWORD.
source "$(dirname "$0")/lib.sh"
require docker cosign
: "${COSIGN_KEY:?path to the cosign private key}"
# Jenkins drops variables with empty values, and cosign then prompts for the password.
export COSIGN_PASSWORD="${COSIGN_PASSWORD:-}"

service="$1"
repository="$(push_image "$service")"
# The local registry can time out while the machine is busy; layers already sent are kept.
for attempt in 1 2 3; do
    docker push -q "$repository:$TAG" && break
    [[ $attempt -lt 3 ]] || { echo "could not push $repository:$TAG" >&2; exit 1; }
    echo "push failed; retrying in 30 seconds" >&2
    sleep 30
done
digest="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' \
    "$repository:$TAG" | grep -F "${repository#docker.io/}@" | head -n1 | cut -d@ -f2)"
[[ "$digest" == sha256:* ]] || { echo "could not determine the digest of $repository" >&2; exit 1; }

# The key stays local and nothing is uploaded to a public transparency log, so signing
# and verification work offline.
cosign sign --yes --tlog-upload=false --key "$COSIGN_KEY" "$repository@$digest"
sbom="$REPORTS/sbom/$service.cdx.json"
if [[ -f "$sbom" ]]; then
    cosign attest --yes --tlog-upload=false --key "$COSIGN_KEY" \
        --type cyclonedx --predicate "$sbom" "$repository@$digest"
fi

mkdir -p "$DIGESTS"
echo "$digest" > "$DIGESTS/$service"
echo "signed $repository@$digest"
