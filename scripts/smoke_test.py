"""Post-deploy smoke test through the public entry point: ask, cite, verify.

With --require-corpus off, an empty system (no published corpus yet) passes after the
login and version listing succeed.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.lexclient import ApiError, Client  # noqa: E402

QUESTION = "How long must a controller retain access logs?"


def connect(url: str | None, wait: float) -> Client:
    deadline = time.monotonic() + wait
    while True:
        try:
            client = Client(url).login("user")
            client.get("/versions")
            return client
        except (ApiError, OSError) as error:
            if time.monotonic() > deadline:
                raise SystemExit(f"system did not become ready: {error}") from error
            time.sleep(3)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url")
    parser.add_argument("--wait", type=float, default=120)
    parser.add_argument("--require-corpus", action="store_true")
    args = parser.parse_args()

    client = connect(args.url, args.wait)
    current = next((v for v in client.get("/versions") if v["current"]), None)
    if current is None:
        print("no corpus version published yet")
        return 1 if args.require_corpus else 0
    answer = client.post("/ask", {"question": QUESTION, "sector": "law"})
    assert answer["citations"], f"answer has no citations: {answer['answer']}"
    report = client.get(f"/receipts/{answer['receipt']['receiptId']}/verify")
    for check in report["checks"]:
        print(f"  {check['status']:7} {check['name']}: {check['detail']}")
    assert report["verdict"] != "INVALID", "the fresh receipt does not verify"
    print(f"smoke test passed on corpus {current['tag']}: {answer['answer']}")
    print(f"receipt {answer['receipt']['receiptId']} -> {report['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
