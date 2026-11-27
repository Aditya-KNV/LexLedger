import math

from fastapi.testclient import TestClient

from embedding_service.backends import DIMENSION, HashEmbedder
from embedding_service.main import CachingEmbedder, Settings, build_app

client = TestClient(build_app(Settings(embedding_backend="hash")))


def test_embeddings_are_deterministic_and_normalised():
    first = client.post("/v1/embed", json={"texts": ["capital adequacy", "personal data"]})
    again = client.post("/v1/embed", json={"texts": ["capital adequacy", "personal data"]})
    assert first.status_code == 200
    assert first.json() == again.json()
    for vector in first.json()["embeddings"]:
        assert len(vector) == DIMENSION
        assert math.isclose(sum(v * v for v in vector), 1.0, rel_tol=1e-6)


def test_cache_only_computes_new_texts():
    calls = []

    class Spy(HashEmbedder):
        def embed(self, texts):
            calls.append(list(texts))
            return super().embed(texts)

    cache = CachingEmbedder(Spy(), size=10)
    cache.embed(["a", "b", "a"])
    cache.embed(["b", "c"])
    assert calls == [["a", "b"], ["c"]]


def test_rejects_empty_and_oversized_batches():
    assert client.post("/v1/embed", json={"texts": []}).status_code == 422
    assert client.post("/v1/embed", json={"texts": ["x"] * 65}).status_code == 422


def test_probes_and_metrics():
    assert client.get("/health/liveness").json() == {"status": "UP"}
    assert client.get("/health/readiness").status_code == 200
    assert "http_server_requests_seconds" in client.get("/metrics").text
