"""Knowledge pipeline: index what changed at a corpus tag, gate it, then publish or reject.

    python scripts/corpus_release.py --repo .corpus-repo --tag v2024.1

Exit status: 0 published (or already published), 1 rejected by the gate or failed.
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval import gate  # noqa: E402
from scripts.lexclient import Client, git  # noqa: E402

CORPUS_DIRS = ("law", "finance")


def read_file(repo: str, commit: str, path: str) -> str:
    return git(repo, "show", f"{commit}:{path}")


def list_files(repo: str, commit: str) -> list[str]:
    listing = git(repo, "ls-tree", "-r", "--name-only", commit, "--", *CORPUS_DIRS)
    return [p for p in listing.splitlines() if p.endswith(".md")]


def changed_files(repo: str, base: str | None, commit: str) -> list[dict]:
    """Only files that differ from the live version; ``content`` is None for deletions."""
    if base is None:
        changes = [("A", path) for path in list_files(repo, commit)]
    else:
        diff = git(repo, "diff", "--name-status", "--no-renames", base, commit, "--",
                   *CORPUS_DIRS)
        changes = [tuple(line.split("\t", 1)) for line in diff.splitlines()]
    return [
        {"path": path, "content": None if kind == "D" else read_file(repo, commit, path)}
        for kind, path in changes
        if path.endswith(".md")
    ]


def wait_for_indexing(client: Client, tag: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        progress = client.get(f"/versions/{tag}")["progress"]
        if progress["dead"] or not progress["pending"]:
            return progress
        if time.monotonic() > deadline:
            raise TimeoutError(f"indexing {tag} still has {progress['pending']} pending jobs")
        time.sleep(1)


def release(client: Client, repo: str, tag: str, timeout: float = 300) -> dict:
    commit = git(repo, "rev-parse", f"refs/tags/{tag}^{{commit}}").strip()
    versions = client.get("/versions")
    if any(v["tag"] == tag and v["status"] == "published" for v in versions):
        print(f"{tag} is already published")
        return {"tag": tag, "passed": True, "reasons": []}
    current = next((v for v in versions if v["current"]), None)
    base = current["commit"] if current else None
    files = changed_files(repo, base, commit)
    as_of = json.loads(read_file(repo, commit, "corpus.json"))["asOf"]
    print(f"releasing {tag} ({commit[:10]}): {len(files)} changed file(s)")
    for change in files:
        print(f"  {'deleted' if change['content'] is None else 'changed'}: {change['path']}")

    version = client.post(
        "/versions",
        {"tag": tag, "commit": commit, "asOf": as_of, "baseCommit": base, "files": files},
    )
    try:
        progress = wait_for_indexing(client, tag, timeout)
        print(f"indexed: {progress['added']} provision rows added, {progress['closed']} closed")
        if progress["dead"]:
            report = {"tag": tag, "passed": False, "recallAt5": None,
                      "reasons": [f"{progress['dead']} indexing job(s) failed permanently"]}
        else:
            corpus = {p: read_file(repo, commit, p) for p in list_files(repo, commit)}
            baseline = current["recallAt5"] if current else None
            report = gate.evaluate(client, version, corpus, baseline)
    except BaseException as error:
        # Never leave a half-built candidate blocking the next release.
        client.post(f"/versions/{tag}/reject",
                    {"report": {"reasons": [f"pipeline error: {error}"]}})
        raise
    decision = "promote" if report["passed"] else "reject"
    client.post(f"/versions/{tag}/{decision}",
                {"recallAt5": report["recallAt5"], "report": report})
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".corpus-repo")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--url", help="web UI or gateway URL (default: $LEXLEDGER_URL)")
    parser.add_argument("--report", type=Path, help="write the gate report to this file")
    args = parser.parse_args()
    report = release(Client(args.url).login("pipeline"), args.repo, args.tag)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if report["passed"]:
        print(f"PASSED: {args.tag} is published")
        return 0
    print(f"FAILED: {args.tag} was rejected; the previous version stays live")
    return 1


if __name__ == "__main__":
    sys.exit(main())
