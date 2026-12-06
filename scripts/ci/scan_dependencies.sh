#!/usr/bin/env bash
# Fail on fixable HIGH or CRITICAL vulnerabilities in declared dependencies.
# DEMO_VULNERABLE_DEP=true adds the seeded vulnerable manifest to show the gate failing.
source "$(dirname "$0")/lib.sh"
require trivy syft mvn

mkdir -p "$REPORTS/sbom"
syft scan "dir:$ROOT/services" -q -o "cyclonedx-json=$REPORTS/sbom/dependencies.cdx.json"

failed=0
scan() {
    echo "== dependency scan: $2"
    trivy "$1" --scanners vuln --severity "$SEVERITY" --ignore-unfixed --exit-code 1 \
        "${@:3}" "$2" || failed=1
}

# Python: the pinned manifests.
scan fs libs
scan fs services --skip-files '**/pom.xml' --skip-dirs '**/target'
# Java: the jars the test stage built, which hold exactly the resolved dependencies.
# (Resolving pom.xml here would query Maven Central and be rate limited.)
for service in "${JAVA_SERVICES[@]}"; do
    jar="services/$service/target/app.jar"
    if [[ ! -f "$jar" ]]; then
        mvn -B -q -f "services/$service/pom.xml" -DskipTests package
    fi
    sbom="$REPORTS/sbom/$service-dependencies.cdx.json"
    syft scan "file:$jar" -q -o "cyclonedx-json=$sbom"
    scan sbom "$sbom"
done

if [[ "${DEMO_VULNERABLE_DEP:-false}" == "true" ]]; then
    scan fs security/seeded-vulnerable
fi
exit "$failed"
