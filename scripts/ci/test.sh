#!/usr/bin/env bash
# Lint, unit, contract, property and integration tests against a disposable PostgreSQL.
#   scripts/ci/test.sh
source "$(dirname "$0")/lib.sh"
require docker python3 mvn

container="lexledger-test-$$"
port="${TEST_DB_PORT:-55433}"
password="test-$RANDOM$RANDOM"
trap 'docker rm -f "$container" >/dev/null 2>&1 || true' EXIT

docker run -d --name "$container" --memory 384m \
    -e POSTGRES_PASSWORD="$password" -e POSTGRES_DB=lextest \
    -p "127.0.0.1:$port:5432" pgvector/pgvector:0.8.7-pg16 >/dev/null
for _ in $(seq 60); do
    # TCP, because the initialisation server listens on the socket only.
    docker exec "$container" pg_isready -q -h 127.0.0.1 -U postgres && break
    sleep 1
done

venv="${VENV:-$ROOT/.venv}"
[[ -x "$venv/bin/python" ]] || python3 -m venv "$venv"
"$venv/bin/pip" install -q -r requirements-dev.txt

mkdir -p "$REPORTS"
"$venv/bin/ruff" check .
TEST_DATABASE_URL="postgresql://postgres:$password@127.0.0.1:$port/lextest" \
    REQUIRE_DATABASE_TESTS=1 \
    "$venv/bin/python" -m pytest --junitxml="$REPORTS/pytest.xml"

# The Python run above migrated the schema that the Java integration tests use.
for service in "${JAVA_SERVICES[@]}"; do
    TEST_DATABASE_JDBC_URL="jdbc:postgresql://127.0.0.1:$port/lextest" \
        TEST_DATABASE_USER=postgres TEST_DATABASE_PASSWORD="$password" \
        mvn -B -q -f "services/$service/pom.xml" verify
done
