"""Small standard-library client for the public API, shared by the operational scripts."""

import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://localhost:8088"


class ApiError(RuntimeError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body[:500]}")
        self.status = status


def load_env(path: Path = Path(".env")) -> None:
    """Fill unset environment variables from a local .env file, if there is one."""
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            name, separator, value = line.partition("=")
            if separator and not name.startswith("#"):
                os.environ.setdefault(name.strip(), value.strip())


class Client:
    def __init__(self, base_url: str | None = None, timeout: float = 60) -> None:
        self.base_url = (base_url or os.environ.get("LEXLEDGER_URL") or DEFAULT_URL).rstrip("/")
        if urllib.parse.urlparse(self.base_url).scheme not in ("http", "https"):
            raise ValueError(f"not an HTTP URL: {self.base_url}")
        self.timeout = timeout
        self.token: str | None = None

    def request(self, method: str, path: str, body=None, *, retries: int = 5):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None if body is None else json.dumps(body).encode()
        for attempt in range(retries + 1):
            request = urllib.request.Request(
                f"{self.base_url}/api/v1{path}", data=data, headers=headers, method=method
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read() or b"null")
            except urllib.error.HTTPError as error:
                if error.code == 429 and attempt < retries:
                    time.sleep(int(error.headers.get("Retry-After", "1")))
                    continue
                raise ApiError(error.code, error.read().decode(errors="replace")) from error

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body):
        return self.request("POST", path, body)

    def login(self, role: str) -> "Client":
        load_env()
        variable = f"{role.upper()}_PASSWORD"
        password = os.environ.get(variable)
        if not password:
            raise SystemExit(f"set {variable} (or run from a directory with a .env file)")
        self.token = self.post("/auth/login", {"username": role, "password": password})["token"]
        return self


def git(repo: str | Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotepath=false", *args],
        check=True, capture_output=True, encoding="utf-8",
    ).stdout
