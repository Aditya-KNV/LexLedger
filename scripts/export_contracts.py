"""Regenerate the OpenAPI contracts of the Python services.

Run this only when an API change is intended; the diff is then reviewed in the pull
request. Contract tests fail whenever code and committed contract disagree.
"""

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def specifications() -> dict[str, dict]:
    from embedding_service import main as embedding
    from ingestion_service import main as ingestion
    from orchestrator_verifier import main as orchestrator
    from retrieval_service import main as retrieval

    database = "postgresql://unused@127.0.0.1:1/unused"  # never connected to
    apps = {
        "embedding-service": embedding.build_app(
            embedding.Settings(embedding_backend="hash")
        ),
        "ingestion-service": ingestion.build_app(
            ingestion.Settings(database_url=database, worker_enabled=False)
        ),
        "retrieval-service": retrieval.build_app(retrieval.Settings(database_url=database)),
        "orchestrator-verifier": orchestrator.build_app(
            orchestrator.Settings(internal_token="unused")
        ),
    }
    return {name: app.openapi() for name, app in apps.items()}


def main() -> None:
    for name, specification in specifications().items():
        target = ROOT / "contracts" / "openapi" / f"{name}.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            yaml.safe_dump(specification, sort_keys=True, width=100),
            encoding="utf-8",
            newline="\n",
        )
        print(f"wrote {target.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "libs/py-common")] + [
        str(ROOT / "services" / s)
        for s in ("embedding-service", "ingestion-service", "retrieval-service",
                  "orchestrator-verifier")
    ]
    main()
