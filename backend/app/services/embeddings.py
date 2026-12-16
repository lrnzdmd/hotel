from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import httpx

from app.core.config import get_settings


class EmbeddingError(RuntimeError):
    """Raised when local llama-embed server returns an unexpected response."""


class EmbeddingClient(Protocol):
    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate normalized embedding vectors for a batch of texts."""
        ...


def normalize_vector(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0.0:
        return vec
    return [v / norm for v in vec]


class LlamaServerEmbeddingClient:
    """100% local embedding client talking exclusively to llama.cpp (`llama-server`)."""

    def __init__(self, base_url: str, *, expected_dim: int = 1024, timeout: float = 30.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._expected_dim = expected_dim
        self._timeout = timeout

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        async with httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout) as client:
            response = await client.post("/v1/embeddings", json={"input": texts})
            if response.status_code == 404:
                # Fallback to native llama-server /embedding endpoint
                vectors: list[list[float]] = []
                for text in texts:
                    native = await client.post("/embedding", json={"content": text})
                    native.raise_for_status()
                    payload = native.json()
                    vec = _extract_native_embedding(payload)
                    vectors.append(self._validate_and_normalize(vec))
                return vectors

            response.raise_for_status()
            body = response.json()
            data = body.get("data")
            if not isinstance(data, list) or len(data) != len(texts):
                raise EmbeddingError("llama-embed returned mismatched embedding batch size")

            ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
            return [self._validate_and_normalize(item["embedding"]) for item in ordered]

    def _validate_and_normalize(self, raw: object) -> list[float]:
        if not isinstance(raw, list) or len(raw) != self._expected_dim:
            actual = len(raw) if isinstance(raw, list) else type(raw).__name__
            raise EmbeddingError(f"Expected embedding dimension {self._expected_dim}, got {actual}")
        floats = [float(x) for x in raw]
        return normalize_vector(floats)


def _extract_native_embedding(payload: object) -> list[float]:
    if isinstance(payload, list) and payload:
        first = payload[0]
        if isinstance(first, dict) and "embedding" in first:
            emb = first["embedding"]
            if isinstance(emb, list) and emb and isinstance(emb[0], list):
                return [float(x) for x in emb[0]]
            if isinstance(emb, list):
                return [float(x) for x in emb]
    if isinstance(payload, dict) and "embedding" in payload:
        emb = payload["embedding"]
        if isinstance(emb, list):
            return [float(x) for x in emb]
    raise EmbeddingError("Unexpected response format from llama-server /embedding")


class DeterministicHashEmbeddingClient:
    """Deterministic local bag-of-tokens + char-trigram embedder for offline unit tests."""

    def __init__(self, dim: int = 1024) -> None:
        self._dim = dim

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = re.findall(r"[a-z0-9àèéìòù]+", text.lower())
        features: list[str] = list(tokens)
        for token in tokens:
            if len(token) >= 4:
                for i in range(len(token) - 2):
                    features.append(f"3g:{token[i : i + 3]}")
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self._dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        return normalize_vector(vec)


def get_embedding_client() -> EmbeddingClient:
    settings = get_settings()
    if settings.app_env == "test":
        return DeterministicHashEmbeddingClient(dim=settings.embedding_dim)
    return LlamaServerEmbeddingClient(
        base_url=settings.llama_embed_url,
        expected_dim=settings.embedding_dim,
        timeout=settings.embedding_timeout_seconds,
    )
