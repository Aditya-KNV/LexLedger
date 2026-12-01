"""Record the audit chain head as a Git tag in the corpus repository.

Verification compares the log with every anchor, so rewriting the whole chain inside the
database is detected. Push the tag to a remote to put it out of reach of the host.
"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.lexclient import Client, git  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".corpus-repo")
    parser.add_argument("--url")
    args = parser.parse_args()
    client = Client(args.url).login("pipeline")
    check = client.get("/audit/verify")
    if not check["valid"]:
        print(f"refusing to anchor a broken chain: {check['reason']}")
        return 1
    head = client.get("/audit/head")
    if not head["seq"]:
        print("audit log is empty; nothing to anchor")
        return 0
    tag = f"audit-head/{head['seq']}-{head['entryHash']}"
    if git(args.repo, "tag", "--list", tag).strip():
        print("head is already anchored")
        return 0
    subprocess.run(["git", "-C", args.repo, "tag", tag], check=True)
    print(f"anchored {tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
