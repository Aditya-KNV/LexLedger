import hashlib
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints
from pydantic_settings import BaseSettings

from embedding_service.backends import DIMENSION, Embedder, HashEmbedder, OnnxEmbedder
from lexcommon.web import create_app


class Settings(BaseSettings):
    embedding_backend: Literal["onnx", "hash"] = "onnx"
    model_dir: Path = Path("/opt/model")
    onnx_threads: int = 1
    cache_size: int = 4096
    log_level: str = "INFO"


Text = Annotated[str, StringConstraints(min_length=1, max_length=8000)]


class EmbedRequest(BaseModel):
    texts: list[Text] = Field(min_length=1, max_length=64)


class EmbedResponse(BaseModel):
    model: str
    dimension: int
    embeddings: list[list[float]]


class CachingEmbedder:
    """LRU cache keyed by content hash."""

    def __init__(self, inner: Embedder, size: int) -> None:
        self.inner = inner
        self.size = size
        self._cache: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = threading.Lock()

    def embed(self, texts: list[str]) -> list[list[float]]:
        keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
        with self._lock:
            found = {k: self._cache[k] for k in keys if k in self._cache}
            for key in found:
                self._cache.move_to_end(key)
        missing = {k: t for k, t in zip(keys, texts, strict=True) if k not in found}
        if missing:
            computed = self.inner.embed(list(missing.values()))
            found.update(zip(missing, computed, strict=True))
            with self._lock:
                for key in missing:
                    self._cache[key] = found[key]
                while len(self._cache) > self.size:
                    self._cache.popitem(last=False)
        return [found[k] for k in keys]


def build_app(settings: Settings | None = None):
    settings = settings or Settings()
    backend: Embedder = (
        HashEmbedder()
        if settings.embedding_backend == "hash"
        else OnnxEmbedder(settings.model_dir, settings.onnx_threads)
    )
    embedder = CachingEmbedder(backend, settings.cache_size)
    app = create_app("embedding-service", log_level=settings.log_level)

    @app.post("/v1/embed", response_model=EmbedResponse)
    def embed(request: EmbedRequest):
        return EmbedResponse(
            model=backend.name, dimension=DIMENSION, embeddings=embedder.embed(request.texts)
        )

    return app
