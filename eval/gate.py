"""Evaluation gate for a candidate corpus version.

Checks, against the running system in its deterministic offline mode:

* recall@5 on the hand-written golden questions: an absolute minimum, and no drop of more
  than two points against the live version;
* temporal property: nothing effective after the version's date, or not valid at it, is
  ever returned;
* repeal property: a repealed provision is never presented;
* sector property: a query for one sector never returns the other;
* citation property: every claim shown to a user cites a returned passage.

The temporal and repeal oracles read the corpus files from Git, so they do not trust the
fields the service reports about itself.
"""

import json
import re
from datetime import date
from pathlib import Path

GOLDEN = Path(__file__).parent / "golden"
SECTORS = ("law", "finance")
MIN_RECALL = 0.85
MAX_DROP = 0.02

_HEADING = re.compile(r"^## Section (\d+[A-Z]?)\s*:", re.MULTILINE)


def provisions_in(files: dict[str, str]) -> dict[tuple[str, str], dict]:
    """(document, key) -> effective date and status, read from the corpus text itself."""
    found = {}
    for path, text in files.items():
        parts = _HEADING.split(text.replace("\r\n", "\n"))
        for number, body in zip(parts[1::2], parts[2::2], strict=True):
            effective = re.search(r"^Effective:\s*(\S+)", body, re.MULTILINE)
            status = re.search(r"^Status:\s*(\S+)", body, re.MULTILINE)
            found[(path, f"s{number.lower()}")] = {
                "effective": date.fromisoformat(effective[1]),
                "status": status[1].lower() if status else "active",
            }
    return found


def violations(
    results: list[dict], sector: str, version: dict, oracle: dict[tuple[str, str], dict]
) -> list[str]:
    problems = []
    as_of = date.fromisoformat(version["asOf"])
    for item in results:
        name = f"{item['docPath']} {item['provisionKey']}"
        truth = oracle.get((item["docPath"], item["provisionKey"]))
        if truth is None:
            problems.append(f"temporal: {name} does not exist at {version['tag']}")
            continue
        if truth["effective"] > as_of:
            problems.append(f"temporal: {name} takes effect after {version['asOf']}")
        if truth["status"] == "repealed":
            problems.append(f"repeal: {name} is repealed at {version['tag']}")
        if item["sector"] != sector:
            problems.append(f"sector: {name} returned for a {sector} query")
    return problems


def evaluate(client, version: dict, files: dict[str, str], baseline: float | None) -> dict:
    """Run every check for ``version``; ``client`` must be signed in as the pipeline."""
    oracle = provisions_in(files)
    problems: list[str] = []
    questions = []
    per_sector = {}
    claims = cited = 0
    for sector in SECTORS:
        golden = json.loads((GOLDEN / f"{sector}.json").read_text(encoding="utf-8"))
        hits = []
        for item in golden:
            body = {"query": item["question"], "sector": sector, "asOf": version["tag"], "k": 5}
            results = client.post("/search", body)["results"]
            problems += violations(results, sector, version, oracle)
            returned = {(r["docPath"], r["provisionKey"]) for r in results}
            expected = {(e["doc"], e["key"]) for e in item["expected"]}
            recall = len(expected & returned) / len(expected)
            hits.append(recall)
            questions.append({"id": item["id"], "recall": recall})

            answer = client.post(
                "/ask",
                {"question": item["question"], "sector": sector, "asOf": version["tag"]},
            )
            problems += violations(answer["citations"], sector, version, oracle)
            shown = [c for c in answer["claims"] if c["verdict"] != "unsupported"]
            claims += len(shown)
            cited += sum(
                1 for c in shown
                if c["citation"] and c["citation"] <= len(answer["citations"])
            )
        per_sector[sector] = sum(hits) / len(hits)

    recall = sum(q["recall"] for q in questions) / len(questions)
    coverage = cited / claims if claims else 0.0
    reasons = []
    if recall < MIN_RECALL:
        reasons.append(f"recall@5 {recall:.3f} is below the minimum {MIN_RECALL}")
    if baseline is not None and baseline - recall > MAX_DROP + 1e-9:
        reasons.append(f"recall@5 fell from {baseline:.3f} to {recall:.3f}")
    if coverage < 1.0:
        reasons.append(f"only {coverage:.1%} of claims cite a retrieved passage")
    reasons += sorted(set(problems))
    return {
        "tag": version["tag"],
        "passed": not reasons,
        "recallAt5": round(recall, 4),
        "baselineRecallAt5": baseline,
        "recallBySector": per_sector,
        "citationCoverage": round(coverage, 4),
        "failedQuestions": [q["id"] for q in questions if q["recall"] < 1],
        "reasons": reasons,
    }
