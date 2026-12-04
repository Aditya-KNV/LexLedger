"""API contract tests for the Python services, and the evaluation gate's oracles."""

from pathlib import Path

import pytest
import yaml

from eval import gate
from scripts.export_contracts import specifications

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts" / "openapi"


@pytest.fixture(scope="module")
def actual():
    return specifications()


@pytest.mark.parametrize(
    "service",
    ["embedding-service", "ingestion-service", "retrieval-service", "orchestrator-verifier"],
)
def test_service_matches_its_contract(actual, service):
    contract = yaml.safe_load((CONTRACTS / f"{service}.yaml").read_text(encoding="utf-8"))
    assert actual[service] == contract, (
        "API changed: if intended, run python scripts/export_contracts.py and review the diff"
    )


CORPUS = {
    "law/a.md": "# A\n\n## Section 1: Now\nEffective: 2024-01-01\n\nx\n\n"
    "## Section 2: Later\nEffective: 2030-01-01\n\ny\n\n"
    "## Section 3: Gone\nEffective: 2024-01-01\nStatus: repealed\n\nz\n"
}
VERSION = {"tag": "v1", "asOf": "2024-06-01"}


def result(key, sector="law"):
    return {"docPath": "law/a.md", "provisionKey": key, "sector": sector}


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (result("s1"), []),
        (result("s2"), ["temporal"]),
        (result("s3"), ["repeal"]),
        (result("s9"), ["temporal"]),
        (result("s1", "finance"), ["sector"]),
    ],
)
def test_gate_detects_property_violations(item, expected):
    problems = gate.violations([item], "law", VERSION, gate.provisions_in(CORPUS))
    assert [p.split(":")[0] for p in problems] == expected


@pytest.mark.parametrize("sector", gate.SECTORS)
def test_golden_questions_point_at_provisions_in_the_seed_corpus(sector):
    import json
    import runpy

    seed = runpy.run_path(str(CONTRACTS.parents[1] / "corpus-seed" / "build.py"))
    known = {(path, f"s{n}") for path, doc in seed["BASE"].items() for n in doc["sections"]}
    for item in json.loads((gate.GOLDEN / f"{sector}.json").read_text(encoding="utf-8")):
        for expected in item["expected"]:
            assert (expected["doc"], expected["key"]) in known, item["id"]
