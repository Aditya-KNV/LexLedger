#!/usr/bin/env bash
# Demonstration: edit one audit row (or put it back), so receipt verification fails.
#   scripts/demo/tamper_audit.sh tamper|restore [compose|k8s]
set -euo pipefail
cd "$(dirname "$0")/../.."

action="${1:?tamper or restore}"
target="${2:-compose}"
case "$action" in
    tamper)
        sql="UPDATE audit_log SET payload = payload || ' ' WHERE seq = 1 AND payload NOT LIKE '% ';" ;;
    restore) sql="UPDATE audit_log SET payload = rtrim(payload) WHERE seq = 1;" ;;
    *) echo "unknown action: $action" >&2; exit 2 ;;
esac

if [[ "$target" == k8s ]]; then
    kubectl -n "${NAMESPACE:-lexledger}" exec -i postgres-0 -- \
        psql -v ON_ERROR_STOP=1 -U lexledger -d lexledger -c "$sql"
else
    docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U lexledger -d lexledger -c "$sql"
fi
