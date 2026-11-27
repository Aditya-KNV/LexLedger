"""Embedding backends: a real ONNX model, and a dependency-free deterministic one for tests."""

import hashlib
import math
import re
from pathlib import Path
from typing import Protocol

DIMENSION = 384


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    """Signed feature hashing of words. Lexical only, but stable across machines."""

    name = "hash-v1"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    @staticmethod
    def _one(text: str) -> list[float]:
        vector = [0.0] * DIMENSION
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            digest = hashlib.sha256(word.encode()).digest()
            index = int.from_bytes(digest[:4], "big") % DIMENSION
            vector[index] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0:
            vector[0] = norm = 1.0
        return [v / norm for v in vector]


class OnnxEmbedder:
    """all-MiniLM-L6-v2 on ONNX Runtime with mean pooling and L2 normalisation."""

    name = "all-MiniLM-L6-v2"

    def __init__(self, model_dir: Path, threads: int = 1, max_tokens: int = 256) -> None:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        # The arena keeps peak allocations forever; off keeps us inside small memory limits.
        options.enable_cpu_mem_arena = False
        self._session = ort.InferenceSession(
            str(model_dir / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=max_tokens)

    def embed(self, texts: list[str]) -> list[list[float]]:
        # One text at a time: padding then never changes a result, so vectors are reproducible.
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        np = self._np
        encoded = self._tokenizer.encode(text)
        feed = {
            "input_ids": np.array([encoded.ids], dtype=np.int64),
            "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
        }
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        mask = feed["attention_mask"][..., None].astype(np.float32)
        pooled = (hidden * mask).sum(axis=1) / np.clip(mask.sum(axis=1), 1e-9, None)
        pooled /= np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9, None)
        return pooled[0].tolist()
