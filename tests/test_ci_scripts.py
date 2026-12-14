"""scripts/ci/deploy.sh and changed_services.sh against stub helm and cosign.

The stubs keep a fake release history in a temporary directory, so nothing here touches a
cluster, a registry or the repository's reports. The stub upgrade behaves like
``helm upgrade --atomic``: a failure records the failed revision and a rollback.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICES = [
    "embedding-service", "ingestion-service", "retrieval-service", "orchestrator-verifier",
    "gateway-auth", "review-audit", "web-ui",
]
LOCAL = ("localhost:5000", "lexledger")
HUB = ("docker.io", "someaccount")

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

HELM_STUB = r'''
import json, os, sys, time
from datetime import datetime

state_path = os.environ["STUB_HELM_STATE"]
state = json.load(open(state_path)) if os.path.exists(state_path) else {"history": []}
argv = sys.argv[1:]


def save():
    json.dump(state, open(state_path, "w"), indent=1)


def helm_time(t):
    # Helm prints nanoseconds and a UTC offset.
    text = datetime.fromtimestamp(t).astimezone().isoformat(timespec="microseconds")
    return text[:26] + "123" + text[26:]


def set_strings(args):
    values = {}
    for i, arg in enumerate(args):
        if arg == "--set-string":
            key, _, value = args[i + 1].partition("=")
            node = values
            *parents, leaf = key.split(".")
            for part in parents:
                node = node.setdefault(part, {})
            node[leaf] = value
    return values


def revision(number=None):
    history = state["history"]
    if not history:
        sys.exit("Error: release: not found")
    if number is None:
        return history[-1]
    return next(r for r in history if r["revision"] == number)


def add(status, values, description):
    for r in state["history"]:
        if r["status"] == "deployed":
            r["status"] = "superseded"
    number = len(state["history"]) + 1
    state["history"].append({"revision": number, "updated": helm_time(time.time()),
                             "status": status, "values": values,
                             "description": description})


command = argv[0]
if command == "history":
    if not state["history"]:
        sys.exit("Error: release: not found")
    print(json.dumps([{k: r[k] for k in ("revision", "updated", "status", "description")}
                      for r in state["history"]]))
elif command == "get":
    number = int(argv[argv.index("--revision") + 1]) if "--revision" in argv else None
    print(json.dumps(revision(number)["values"]))
elif command == "status":
    print(json.dumps({"info": {"status": revision()["status"]}}))
elif command == "template":
    values = set_strings(argv)
    image = values["image"]
    for name in json.loads(os.environ["STUB_SERVICES"]):
        digest = values.get("services", {}).get(name, {}).get("digest")
        ref = f"{image['registry']}/{image['repositoryPrefix']}/{name}"
        print(f'          image: "{ref}@{digest}"' if digest else f'          image: "{ref}:dev"')
elif command == "upgrade":
    values = set_strings(argv)
    with open(os.environ["STUB_UPGRADES"], "a") as log:
        log.write(json.dumps(values) + "\n")
    if os.environ.get("STUB_UPGRADE_FAIL") == "1":
        previous = next(r for r in reversed(state["history"]) if r["status"] == "deployed")
        add("failed", values, "Upgrade failed: context deadline exceeded")
        add("deployed", previous["values"], f"Rollback to {previous['revision']}")
        save()
        sys.exit("Error: UPGRADE FAILED: release lexledger failed, and has been rolled back")
    add("deployed", values, "Upgrade complete")
    save()
else:
    sys.exit(f"stub helm: unsupported command {argv}")
'''

COSIGN_STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_COSIGN_LOG"
"""


def digest(char: str) -> str:
    return "sha256:" + char * 64


def release_values(digests: dict[str, str], registry=LOCAL, checksum="old") -> dict:
    return {
        "image": {"registry": registry[0], "repositoryPrefix": registry[1]},
        "services": {name: {"digest": d} for name, d in digests.items()},
        "renderChecksum": checksum,
    }


class Env:
    """A temporary bin directory with the stubs, a fake release and a digests directory."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.state = tmp / "helm-state.json"
        self.upgrades = tmp / "upgrades.jsonl"
        self.digests = tmp / "digests"
        self.digests.mkdir()
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        helm = bin_dir / "helm"
        helm.write_text(f"#!{sys.executable}\n{HELM_STUB}")
        cosign = bin_dir / "cosign"
        cosign.write_text(COSIGN_STUB)
        for stub in (helm, cosign):
            stub.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "STUB_HELM_STATE": str(self.state),
            "STUB_UPGRADES": str(self.upgrades),
            "STUB_COSIGN_LOG": str(tmp / "cosign.log"),
            "STUB_SERVICES": json.dumps(SERVICES),
            "COSIGN_PUB": str(tmp / "cosign.pub"),
            "DIGESTS": str(self.digests),
            "REPORTS": str(tmp / "reports"),
            "PUSH_REGISTRY": LOCAL[0],
            "PULL_REGISTRY": LOCAL[0],
            "IMAGE_PREFIX": LOCAL[1],
        }
        for name in ("PREFER_RUNNING", "VALUES_FILES", "RELEASE", "NAMESPACE"):
            self.env.pop(name, None)

    def history(self, *revisions: tuple[str, dict, float]) -> None:
        """Revisions as (status, values, unix time)."""
        self.state.write_text(json.dumps({"history": [
            {"revision": n, "status": status, "values": values,
             "updated": datetime.fromtimestamp(t).astimezone().isoformat(),
             "description": ""}
            for n, (status, values, t) in enumerate(revisions, start=1)
        ]}))

    def record(self, service: str, value: str, at: float | None = None) -> None:
        """A digest file as push_and_sign.sh writes it, optionally back-dated."""
        path = self.digests / service
        path.write_text(value + "\n")
        if at is not None:
            os.utime(path, (at, at))

    def recorded(self) -> dict[str, str]:
        return {p.name: p.read_text().strip() for p in self.digests.iterdir()}

    def deploy(self, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", "scripts/ci/deploy.sh"], cwd=ROOT, text=True,
                              capture_output=True, env={**self.env, **extra}, check=False)

    def changed(self, target=LOCAL, base="HEAD") -> list[str]:
        env = {**self.env, "PUSH_REGISTRY": target[0], "PULL_REGISTRY": target[0],
               "IMAGE_PREFIX": target[1]}
        result = subprocess.run(["bash", "scripts/ci/changed_services.sh", base], cwd=ROOT,
                                text=True, capture_output=True, env=env, check=True)
        return result.stdout.split()

    def deployed_digests(self) -> list[dict[str, str]]:
        """The service digests of each upgrade attempted, in order."""
        if not self.upgrades.exists():
            return []
        return [{name: s["digest"] for name, s in json.loads(line)["services"].items()}
                for line in self.upgrades.read_text().splitlines()]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


OLD = {name: digest("1") for name in SERVICES}  # what runs before the failed upgrade
BAD = {**OLD, "web-ui": digest("2")}             # the upgrade that failed and was rolled back
NEW = digest("3")                                 # a later build of web-ui


# 1. A failed upgrade followed by a rollback does not deploy stale digests.

def test_after_a_rollback_the_rolled_back_digest_is_not_redeployed(env):
    now = time.time()
    env.history(("superseded", release_values(OLD), now - 300),
                ("failed", release_values(BAD), now - 200),
                ("deployed", release_values(OLD), now - 100))  # "Rollback to 1"
    env.record("web-ui", BAD["web-ui"], at=now - 250)           # left by the failed run
    result = env.deploy()
    assert result.returncode == 0, result.stderr
    assert env.recorded()["web-ui"] == OLD["web-ui"]
    assert all(d == OLD for d in env.deployed_digests())


def test_digests_are_never_carried_forward_from_a_failed_revision(env):
    # The upgrade failed and its rollback never happened (for example, helm was killed):
    # the newest revision holds the bad digest, the last deployed one the good digest.
    now = time.time()
    env.history(("deployed", release_values(OLD), now - 300),
                ("failed", release_values(BAD), now - 200))
    result = env.deploy()
    assert result.returncode == 0, result.stderr
    assert env.recorded() == OLD
    assert env.deployed_digests() == [OLD]


def test_digest_files_older_than_the_running_release_are_ignored(env):
    now = time.time()
    env.history(("deployed", release_values(OLD), now - 100))
    for name in SERVICES:
        env.record(name, digest("9"), at=now - 1000)  # leftovers from an earlier run
    result = env.deploy()
    assert result.returncode == 0, result.stderr
    assert "release unchanged" in result.stdout or env.deployed_digests() == [OLD]
    assert env.deployed_digests() in ([], [OLD])
    assert env.recorded() == OLD


# 2. A newly built digest is preserved on retry.

def test_new_digest_survives_a_retry_after_an_interrupted_upgrade(env):
    now = time.time()
    env.history(("deployed", release_values(OLD), now - 300),
                ("pending-upgrade", release_values({**OLD, "web-ui": NEW}), now - 100))
    env.record("web-ui", NEW, at=now - 200)  # pushed and signed before the upgrade began
    result = env.deploy()
    assert result.returncode == 0, result.stderr
    assert env.deployed_digests() == [{**OLD, "web-ui": NEW}]
    assert env.recorded()["web-ui"] == NEW


def test_atomic_failure_then_rebuild_deploys_the_new_digest(env):
    now = time.time()
    env.history(("deployed", release_values(OLD), now - 300))
    env.record("web-ui", NEW)
    failed = env.deploy(STUB_UPGRADE_FAIL="1")
    assert failed.returncode != 0
    assert env.deployed_digests() == [{**OLD, "web-ui": NEW}]

    # Re-running the deploy alone does not bring back what --atomic just rolled back...
    time.sleep(0.05)
    rerun = env.deploy()
    assert rerun.returncode == 0, rerun.stderr
    assert env.deployed_digests()[1:] in ([], [OLD])

    # ...but the retried build, which pushes and signs the image again, deploys it.
    env.record("web-ui", NEW)
    retry = env.deploy()
    assert retry.returncode == 0, retry.stderr
    assert env.deployed_digests()[-1] == {**OLD, "web-ui": NEW}


def test_new_digest_is_deployed_alongside_the_running_ones(env):
    now = time.time()
    env.history(("deployed", release_values(OLD), now - 100))
    env.record("web-ui", NEW)
    result = env.deploy()
    assert result.returncode == 0, result.stderr
    assert env.deployed_digests() == [{**OLD, "web-ui": NEW}]


# 3. PREFER_RUNNING=true preserves the running release's digests.

def test_prefer_running_keeps_the_running_digests(env):
    now = time.time()
    env.history(("deployed", release_values(OLD), now - 100))
    env.record("web-ui", NEW)  # newer than the release, but PREFER_RUNNING wins
    result = env.deploy(PREFER_RUNNING="true")
    assert result.returncode == 0, result.stderr
    assert env.recorded() == OLD
    assert env.deployed_digests() in ([], [OLD])


def test_prefer_running_uses_the_last_deployed_revision_not_a_failed_one(env):
    now = time.time()
    env.history(("deployed", release_values(OLD), now - 300),
                ("failed", release_values(BAD), now - 200))
    result = env.deploy(PREFER_RUNNING="true")
    assert result.returncode == 0, result.stderr
    assert env.recorded() == OLD
    assert env.deployed_digests() == [OLD]


# 4. Switching between the local registry and Docker Hub rebuilds every service.

@pytest.mark.parametrize(("running", "target"), [(LOCAL, HUB), (HUB, LOCAL),
                                                 (HUB, ("docker.io", "otheraccount"))])
def test_switching_registry_rebuilds_every_service(env, running, target):
    env.history(("deployed", release_values(OLD, registry=running), time.time()))
    assert env.changed(target) == SERVICES


@pytest.mark.parametrize("registry", [LOCAL, HUB])
def test_same_registry_rebuilds_only_changed_services(env, registry):
    env.history(("deployed", release_values(OLD, registry=registry), time.time()))
    assert env.changed(registry) == []  # base HEAD: nothing changed


def test_no_release_yet_falls_back_to_the_diff(env):
    assert env.changed(HUB) == []  # stub helm reports "release: not found"


def test_without_a_usable_base_every_service_is_built(env):
    env.history(("deployed", release_values(OLD), time.time()))
    assert env.changed(LOCAL, base="") == SERVICES
