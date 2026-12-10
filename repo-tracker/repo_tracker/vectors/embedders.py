"""Embedders: text -> vectors. One is chosen by TRACKER_EMBED_PROVIDER.

hash    offline and deterministic (the default, and what the tests use): identifiers are split (camelCase,
        snake_case, paths), and words and word pairs are hashed into TRACKER_EMBED_DIM buckets (default 256) with a
        sign, then L2-normalized. Lexical, not semantic: it finds "save_policy" from "policy save", not from
        "persist the contract". Good enough to wire everything up and test it; swap it for a model for real use.
openai  any OpenAI-compatible POST /embeddings: OpenAI (TRACKER_EMBED_URL defaults to its API), Ollama
        (http://host.docker.internal:11434/v1/embeddings), LM Studio, vLLM. TRACKER_EMBED_MODEL names the model,
        TRACKER_EMBED_API_KEY goes in "Authorization: Bearer".
azure   an Azure OpenAI deployment: TRACKER_EMBED_URL is the deployment's full URL
        (https://<resource>.openai.azure.com/openai/deployments/<deployment>/embeddings?api-version=2024-10-21),
        TRACKER_EMBED_API_KEY goes in "api-key".

An embedder's name is stored with every vector, so vectors of two models never mix: switching models re-embeds
everything on the next sync, and the old model's rows stay until `python -m repo_tracker vectors clear`.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from typing import Any, Protocol

import httpx

from repo_tracker.config import Settings

OPENAI_URL = "https://api.openai.com/v1/embeddings"
_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


class EmbedError(RuntimeError):
    pass


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def close(self) -> None: ...


def words(text: str) -> list[str]:
    """Lower-case words, with identifiers split: "savePolicy_v2" -> save, policy, v, 2."""
    return [w.lower() for w in _WORD.findall(text)]


class HashEmbedder:
    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self.name = f"hash-{dim}"

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = words(text)
        features = tokens + [f"{a} {b}" for a, b in itertools.pairwise(tokens)]
        for feature in features:
            digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
            slot = int.from_bytes(digest[:4], "little") % self.dim
            vec[slot] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm else vec

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def close(self) -> None:
        pass


class HttpEmbedder:
    """OpenAI-compatible /embeddings (provider "openai") or an Azure OpenAI deployment (provider "azure")."""

    def __init__(self, provider: str, url: str, model: str, api_key: str, dim: int = 0, timeout: float = 60,
                 transport: httpx.BaseTransport | None = None) -> None:
        if provider == "azure" and not url:
            raise ValueError("TRACKER_EMBED_PROVIDER=azure needs TRACKER_EMBED_URL (the deployment's embeddings URL)")
        if provider == "openai" and not model:
            raise ValueError("TRACKER_EMBED_PROVIDER=openai needs TRACKER_EMBED_MODEL")
        self.provider, self.model, self.dim = provider, model, dim
        self.url = url or OPENAI_URL
        self.name = f"{provider}:{model or 'deployment'}" + (f"@{dim}" if dim else "")
        headers = {"api-key": api_key} if provider == "azure" else (
            {"authorization": f"Bearer {api_key}"} if api_key else {})
        self._http = httpx.Client(headers=headers, timeout=timeout, transport=transport)

    def embed(self, texts: list[str]) -> list[list[float]]:
        body: dict[str, Any] = {"input": texts}
        if self.model:
            body["model"] = self.model
        if self.dim:
            body["dimensions"] = self.dim
        try:
            response = self._http.post(self.url, json=body)
        except httpx.HTTPError as exc:
            raise EmbedError(f"embedding request failed: {exc}") from exc
        if response.status_code != 200:
            raise EmbedError(f"embedding request failed: HTTP {response.status_code} {response.text[:200]}")
        data = sorted(response.json()["data"], key=lambda d: d["index"])
        vectors = [list(map(float, d["embedding"])) for d in data]
        if len(vectors) != len(texts):
            raise EmbedError(f"asked for {len(texts)} embeddings, got {len(vectors)}")
        if not self.dim and vectors:
            self.dim = len(vectors[0])
        return vectors

    def close(self) -> None:
        self._http.close()


def make_embedder(settings: Settings, transport: httpx.BaseTransport | None = None) -> Embedder:
    provider = settings.embed_provider
    if provider == "hash":
        return HashEmbedder(settings.embed_dim or 256)
    if provider in ("openai", "azure"):
        return HttpEmbedder(provider, settings.embed_url, settings.embed_model, settings.embed_api_key,
                            settings.embed_dim, settings.http_timeout, transport)
    raise ValueError(f"TRACKER_EMBED_PROVIDER={provider!r}: use hash, openai or azure")
