import logging
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Annotated, Literal

import httpx
from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import REGISTRY
from prometheus_client.core import GaugeMetricFamily
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from pydantic.alias_generators import to_camel
from pydantic_settings import BaseSettings

from ingestion_service import repository as repo
from ingestion_service.corpus import CorpusError, sector_of
from ingestion_service.worker import Worker
from lexcommon.db import create_pool, schema_ready
from lexcommon.logging import request_id_var
from lexcommon.web import create_app

log = logging.getLogger("ingestion")


class Settings(BaseSettings):
    database_url: str
    embedding_url: str = "http://embedding-service:8000"
    job_max_attempts: int = 5
    worker_enabled: bool = True
    log_level: str = "INFO"


class HttpEmbeddingClient:
    def __init__(self, base_url: str, timeout: float = 20.0) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=timeout)

    def embed(self, texts: list[str]) -> tuple[str, list[list[float]]]:
        response = self._client.post(
            "/v1/embed", json={"texts": texts}, headers={"x-request-id": request_id_var.get()}
        )
        response.raise_for_status()
        data = response.json()
        return data["model"], data["embeddings"]

    def close(self) -> None:
        self._client.close()


class Api(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


Tag = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
Commit = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{7,64}$")]


class FileIn(Api):
    path: str = Field(max_length=200)
    content: str | None = Field(default=None, max_length=500_000)

    @field_validator("path")
    @classmethod
    def corpus_path(cls, value: str) -> str:
        try:
            sector_of(value)
        except CorpusError as exc:
            raise ValueError(str(exc)) from exc
        return value


class VersionIn(Api):
    tag: Tag
    commit: Commit
    as_of: date
    base_commit: Commit | None = None
    files: list[FileIn] = Field(max_length=200)


class Decision(Api):
    recall_at_5: float | None = Field(default=None, alias="recallAt5", ge=0, le=1)
    report: dict = Field(default_factory=dict)


class VersionOut(Api):
    seq: int
    tag: str
    commit: str
    as_of: date
    status: Literal["candidate", "published", "rejected"]
    current: bool
    recall_at_5: float | None = Field(alias="recallAt5")
    created_at: datetime


class Progress(Api):
    pending: int
    done: int
    dead: int
    added: int
    closed: int


class VersionDetail(VersionOut):
    progress: Progress


def _out(row: dict, current: bool) -> dict:
    return {
        "seq": row["seq"],
        "tag": row["tag"],
        "commit": row["commit_sha"],
        "as_of": row["as_of"],
        "status": row["status"],
        "current": current,
        "recall_at_5": row["recall_at_5"],
        "created_at": row["created_at"],
    }


class QueueCollector:
    """Queue depth and evaluation score, read from the database at scrape time."""

    def __init__(self, pool) -> None:
        self.pool = pool

    def describe(self):
        return []  # avoids a database call when the collector is registered

    def collect(self):
        depth = GaugeMetricFamily("lexledger_queue_depth", "Jobs waiting", labels=["kind"])
        dead = GaugeMetricFamily("lexledger_dead_jobs", "Jobs in the dead-letter table")
        recall = GaugeMetricFamily(
            "lexledger_eval_recall_at_5", "Golden-set recall@5", labels=["tag", "status"]
        )
        current = GaugeMetricFamily(
            "lexledger_current_corpus_version", "Sequence of the live version", labels=["tag"]
        )
        try:
            with self.pool.connection(timeout=2) as conn:
                counts = {"index_file": 0, "embed_chunk": 0}
                for row in conn.execute(
                    "SELECT kind, count(*) AS n FROM jobs WHERE status = 'pending' GROUP BY kind"
                ):
                    counts[row["kind"]] = row["n"]
                for kind, count in counts.items():
                    depth.add_metric([kind], count)
                dead.add_metric(
                    [], conn.execute("SELECT count(*) AS n FROM dead_jobs").fetchone()["n"]
                )
                seen: set[tuple[str, str]] = set()
                for row in repo.list_versions(conn)[:20]:
                    labels = (row["tag"], row["status"])
                    if row["recall_at_5"] is not None and labels not in seen:
                        seen.add(labels)
                        recall.add_metric(list(labels), row["recall_at_5"])
                    if row["is_current"]:
                        current.add_metric([row["tag"]], row["seq"])
        except Exception:
            log.warning("could not collect queue metrics", exc_info=True)
            return
        yield from (depth, dead, recall, current)


def build_app(settings: Settings | None = None):
    settings = settings or Settings()
    pool = create_pool(settings.database_url)
    embedder = HttpEmbeddingClient(settings.embedding_url)
    worker = Worker(pool, embedder, settings.job_max_attempts)
    collector = QueueCollector(pool)

    @asynccontextmanager
    async def lifespan(_app):
        REGISTRY.register(collector)
        if settings.worker_enabled:
            worker.start()
        yield
        if settings.worker_enabled:
            worker.stop()
        REGISTRY.unregister(collector)
        embedder.close()
        pool.close()

    app = create_app(
        "ingestion-service",
        ready=lambda: schema_ready(pool),
        log_level=settings.log_level,
        lifespan=lifespan,
    )

    @app.exception_handler(repo.VersionConflict)
    def conflict(_request: Request, exc: repo.VersionConflict):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(repo.VersionNotFound)
    def missing(_request: Request, exc: repo.VersionNotFound):
        return JSONResponse({"detail": f"unknown corpus version {exc}"}, status_code=404)

    @app.get("/v1/versions", response_model=list[VersionOut])
    def versions():
        with pool.connection() as conn:
            return [_out(r, r["is_current"]) for r in repo.list_versions(conn)]

    @app.post("/v1/versions", response_model=VersionOut, status_code=201)
    def create_version(body: VersionIn, response: Response):
        if len({f.path for f in body.files}) != len(body.files):
            raise HTTPException(422, "duplicate file paths")
        with pool.connection() as conn:
            version, created = repo.create_candidate(
                conn,
                body.tag,
                body.commit,
                body.as_of,
                body.base_commit,
                [repo.FileChange(f.path, f.content) for f in body.files],
            )
            current = repo.current_version(conn)
        if not created:
            response.status_code = 200
        return _out(version, bool(current and current["seq"] == version["seq"]))

    @app.get("/v1/versions/{tag}", response_model=VersionDetail)
    def version_detail(tag: str):
        with pool.connection() as conn:
            version = repo.get_version(conn, tag)
            current = repo.current_version(conn)
            progress = repo.version_progress(conn, version["seq"])
        is_current = bool(current and current["seq"] == version["seq"])
        return {**_out(version, is_current), "progress": progress}

    @app.post("/v1/versions/{tag}/promote", response_model=VersionOut)
    def promote(tag: str, body: Decision):
        if body.recall_at_5 is None:
            raise HTTPException(422, "recallAt5 is required to promote a version")
        with pool.connection() as conn:
            version = repo.promote(conn, tag, body.recall_at_5, body.report)
            current = repo.current_version(conn)
        log.info("published corpus version %s", tag)
        return _out(version, current["seq"] == version["seq"])

    @app.post("/v1/versions/{tag}/reject", response_model=VersionOut)
    def reject(tag: str, body: Decision):
        with pool.connection() as conn:
            version = repo.reject(conn, tag, body.recall_at_5, body.report)
        log.warning("rejected corpus version %s", tag)
        return _out(version, False)

    return app
