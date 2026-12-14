#!/usr/bin/env bash
# Verify every application image's signature, then roll the release out with Helm.
# Services with a recorded digest are updated; the others keep what is running.
# Needs COSIGN_PUB (path to the public key).
#
#   scripts/ci/deploy.sh [extra helm arguments...]
source "$(dirname "$0")/lib.sh"
require helm cosign sha256sum
: "${COSIGN_PUB:?path to the cosign public key}"

release="${RELEASE:-lexledger}"
namespace="${NAMESPACE:-lexledger}"
chart="deploy/helm/lexledger"

args=(--namespace "$namespace" --set-string "image.registry=$PULL_REGISTRY"
    --set-string "image.repositoryPrefix=$IMAGE_PREFIX")
for values in ${VALUES_FILES:-}; do args+=(-f "$values"); done

# Carry forward the digests of services that were not rebuilt, taken from the last revision
# that actually deployed: after a failed or interrupted upgrade the newest revision holds
# the images that were just rolled back. A recorded digest replaces the running one only
# if it was recorded after that release; an older file (left by an earlier run, or from an
# upgrade that was rolled back) would otherwise silently roll the service back. With
# PREFER_RUNNING=true (Ansible re-runs) the running release always wins.
mkdir -p "$DIGESTS"
history="$(mktemp)"
running="$(mktemp)"
rendered="$(mktemp)"
trap 'rm -f "$history" "$running" "$rendered"' EXIT
deployed=""
if helm history "$release" -n "$namespace" -o json >"$history" 2>/dev/null; then
    deployed="$(python3 - "$history" <<'PY'
import json, sys
good = [r for r in json.load(open(sys.argv[1])) or [] if r["status"] == "deployed"]
if good:
    last = max(good, key=lambda r: r["revision"])
    print(last["revision"], last["updated"])
PY
)"
fi
if [[ -n "$deployed" ]] && helm get values "$release" -n "$namespace" \
    --revision "${deployed%% *}" -o json >"$running" 2>/dev/null; then
    python3 - "$running" "$DIGESTS" "${PREFER_RUNNING:-false}" "${deployed#* }" <<'PY'
import json, pathlib, re, sys
from datetime import datetime
values = json.load(open(sys.argv[1])) or {}
# Helm prints nanoseconds; keep the microseconds datetime understands.
deployed_at = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", sys.argv[4])).timestamp()
for name, service in (values.get("services") or {}).items():
    digest = service.get("digest")
    if not digest:
        continue
    target = pathlib.Path(sys.argv[2], name)
    if target.exists():
        recorded = target.read_text().strip()
        if recorded == digest:
            continue
        if sys.argv[3] != "true" and target.stat().st_mtime > deployed_at:
            continue  # built after the running release: this is the update
        print(f"{name}: using the running {digest}, not the recorded {recorded}",
              file=sys.stderr)
    target.write_text(digest + "\n")
PY
fi
for file in "$DIGESTS"/*; do
    [[ -f "$file" ]] || continue
    args+=(--set-string "services.$(basename "$file").digest=$(cat "$file")")
done
args+=("$@")

helm template "$release" "$chart" "${args[@]}" >"$rendered"

# The gate: every application image in what is about to be applied must carry our signature.
mapfile -t images < <(sed -n 's/^ *image: *"\{0,1\}\([^" ]*\)"\{0,1\} *$/\1/p' "$rendered" \
    | grep -F "$PULL_REGISTRY/$IMAGE_PREFIX/" | sort -u)
[[ ${#images[@]} -gt 0 ]] || { echo "no application images found to verify" >&2; exit 1; }
for image in "${images[@]}"; do
    reference="$PUSH_REGISTRY${image#"$PULL_REGISTRY"}"
    if ! cosign verify --key "$COSIGN_PUB" --insecure-ignore-tlog=true "$reference" \
        >/dev/null 2>&1; then
        echo "REFUSED: $image has no valid signature; nothing was deployed" >&2
        exit 1
    fi
    echo "verified $image"
done

checksum="$(sha256sum "$rendered" | cut -d' ' -f1)"
current="$(helm get values "$release" -n "$namespace" -o json 2>/dev/null \
    | python3 -c 'import json,sys; print((json.load(sys.stdin) or {}).get("renderChecksum",""))' \
    2>/dev/null || true)"
status="$(helm status "$release" -n "$namespace" -o json 2>/dev/null \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["info"]["status"])' 2>/dev/null || true)"
if [[ "$checksum" == "$current" && "$status" == deployed ]]; then
    echo "release unchanged"
    exit 0
fi

# --atomic rolls back by itself if the new pods do not become ready.
helm upgrade --install "$release" "$chart" "${args[@]}" \
    --set-string "renderChecksum=$checksum" \
    --create-namespace --atomic --timeout "${HELM_TIMEOUT:-10m}"
echo "release updated"
