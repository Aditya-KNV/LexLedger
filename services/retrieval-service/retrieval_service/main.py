import threading
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal

import httpx
from fastapi import Header, HTTPException
from prometheus_client import Counter
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from pydantic_settings import BaseSettings

from lexcommon.db import create_pool, schema_ready
from lexcommon.logging import request_id_var
from lexcommon.web import create_app
from retrieval_service import search

CACHE_LOOKUPS = Counter("lexledger_retrieval_cache_total", "Result cache lookups", ["outcome"])


class Settings(BaseSettings):
    database_url: str
    embedding_url: str = "http://embedding-service:8000"
    cache_size: int = 512
    log_level: str = "INFO"


class Api(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class SearchRequest(Api):
    query: str = Field(min_length=3, max_length=1000)
    sector: Literal["law", "finance", "all"]
    as_of: str | None = Field(default=None, max_length=64)
    k: int = Field(default=5, ge=1, le=20)


class Version(Api):
    seq: int
    tag: str
    commit: str
    as_of: date


class Passage(Api):
    chunk_id: int
    sector: str
    doc_path: str
    provision_key: str
    chunk_index: int
    instrument: str
    title: str
    body: str
    content_hash: str
    effective_date: date
    status: str
    valid_from: int
    valid_to: int | None
    score: float
    similarity: float | None
    keyword_match: bool


class SearchResponse(Api):
    version: Version
    results: list[Passage]


class LruCache:
    def __init__(self, size: int) -> None:
        self.size = size
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            if key not in self._items:
                return None
            self._items.move_to_end(key)
            return self._items[key]

    def put(self, key, value) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)


def to_passage(row: dict) -> Passage:
    return Passage(
        chunk_id=row["id"],
        valid_from=row["valid_from_seq"],
        valid_to=row["valid_to_seq"],
        **{
            key: row[key]
            for key in (
                "sector", "doc_path", "provision_key", "chunk_index", "instrument", "title",
                "body", "content_hash", "effective_date", "status", "score", "similarity",
                "keyword_match",
            )
        },
    )


def build_app(settings: Settings | None = None):
    settings = settings or Settings()
    pool = create_pool(settings.database_url)
    client = httpx.Client(base_url=settings.embedding_url, timeout=10)
    cache = LruCache(settings.cache_size)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        client.close()
        pool.close()

    app = create_app(
        "retrieval-service",
        ready=lambda: schema_ready(pool),
        log_level=settings.log_level,
        lifespan=lifespan,
    )

    def embed(text: str) -> list[float]:
        try:
            response = client.post(
                "/v1/embed",
                json={"texts": [text]},
                headers={"x-request-id": request_id_var.get()},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(503, "embedding service unavailable") from exc
        return response.json()["embeddings"][0]

    @app.post("/v1/search", response_model=SearchResponse)
    def run_search(
        request: SearchRequest,
        x_user_role: Annotated[str | None, Header(include_in_schema=False)] = None,
    ):
        with pool.connection() as conn:
            try:
                # Only the pipeline may look at a candidate that has not passed the gate.
                version = search.resolve_version(
                    conn, request.as_of, allow_candidate=x_user_role == "pipeline"
                )
            except search.UnknownVersion as exc:
                raise HTTPException(404, f"unknown corpus version: {exc}") from exc
        # A published version never changes, so putting it in the key is all the
        # invalidation needed. Candidates still change and are never cached.
        key = (request.query, request.sector, version["seq"], request.k)
        cacheable = version["status"] == "published"
        cached = cache.get(key) if cacheable else None
        if cached is not None:
            CACHE_LOOKUPS.labels("hit").inc()
            return cached
        CACHE_LOOKUPS.labels("miss").inc()
        vector = embed(request.query)
        with pool.connection() as conn:
            rows = search.hybrid_search(
                conn, version, request.query, vector, request.sector, request.k
            )
        result = SearchResponse(
            version=Version(
                seq=version["seq"],
                tag=version["tag"],
                commit=version["commit_sha"],
                as_of=version["as_of"],
            ),
            results=[to_passage(r) for r in rows],
        )
        if cacheable:
            cache.put(key, result)
        return result

    return app
