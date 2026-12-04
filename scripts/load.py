"""Short load generator for the autoscaling demo. Every query is unique to bypass caches."""

import argparse
import itertools
import sys
import threading
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.lexclient import ApiError, Client  # noqa: E402

TOPICS = ["access logs", "data breach", "refund", "cooling-off period", "capital ratio"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url")
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--threads", type=int, default=12)
    args = parser.parse_args()

    token = Client(args.url).login("pipeline").token
    deadline = time.monotonic() + args.seconds
    counter = itertools.count()
    outcomes: Counter = Counter()
    lock = threading.Lock()

    def worker() -> None:
        client = Client(args.url)
        client.token = token
        while time.monotonic() < deadline:
            n = next(counter)
            query = f"What are the rules on {TOPICS[n % len(TOPICS)]}? request {n} " + "x " * 60
            try:
                client.request(
                    "POST", "/search", {"query": query, "sector": "all"}, retries=2
                )
                result = "ok"
            except ApiError as error:
                result = str(error.status)
            except OSError:
                result = "network"
            with lock:
                outcomes[result] += 1

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(args.threads)]
    for thread in threads:
        thread.start()
    while any(t.is_alive() for t in threads):
        time.sleep(10)
        print(dict(outcomes), flush=True)
    return 0 if outcomes["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
