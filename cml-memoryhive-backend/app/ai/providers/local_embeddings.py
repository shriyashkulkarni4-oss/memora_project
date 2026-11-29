"""Lightweight local ONNX embedding adapter powered by fastembed."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

from app.ai.contracts import EmbeddingRequest, EmbeddingResult
from app.ai.gateway import (
    ProviderCapability,
    ProviderError,
    ProviderErrorCode,
    ProviderHealth,
    ProviderLimits,
    ProviderModel,
    ProviderType,
)

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[tuple[str, str | None], Any] = {}


def _load_text_embedding(model_name: str, cache_dir: str | None) -> Any:
    key = (model_name, cache_dir)
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached
        from fastembed import TextEmbedding

        kwargs: dict[str, Any] = {"model_name": model_name}
        if cache_dir:
            kwargs["cache_dir"] = cache_dir
        instance = TextEmbedding(**kwargs)
        _MODEL_CACHE[key] = instance
        return instance


class LocalEmbeddingAdapter:
    """In-process ONNX embedding adapter requiring no Ollama daemon or API keys."""

    provider_type = ProviderType.LOCAL
    capabilities = frozenset(
        {
            ProviderCapability.EMBEDDINGS,
            ProviderCapability.MODEL_LISTING,
            ProviderCapability.HEALTH,
        }
    )

    def __init__(
        self,
        *,
        default_model: str = "BAAI/bge-small-en-v1.5",
        cache_dir: str | None = None,
        limits: ProviderLimits | None = None,
    ) -> None:
        self.default_model = default_model
        self.cache_dir = cache_dir
        self.limits = limits or ProviderLimits()

    def _embed_sync(self, model_name: str, text: str, is_query: bool) -> list[float]:
        model = _load_text_embedding(model_name, self.cache_dir)
        if is_query and hasattr(model, "query_embed"):
            vectors = list(model.query_embed([text]))
        elif not is_query and hasattr(model, "passage_embed"):
            vectors = list(model.passage_embed([text]))
        else:
            vectors = list(model.embed([text]))
        if not vectors:
            raise ValueError("fastembed returned no vectors")
        raw = vectors[0]
        return raw.tolist() if hasattr(raw, "tolist") else [float(v) for v in raw]

    def warmup(self) -> None:
        """Preload the ONNX embedding model into the shared process cache."""
        _load_text_embedding(self.default_model, self.cache_dir)

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        selected_model = request.model_alias or self.default_model
        if selected_model != self.default_model:
            raise ProviderError(ProviderErrorCode.INVALID_REQUEST, self.provider_type)
        is_query = request.chunk_id.startswith("query:")
        try:
            vector = await asyncio.to_thread(
                self._embed_sync, selected_model, request.text, is_query
            )
        except Exception as exc:
            raise ProviderError(
                ProviderErrorCode.UNAVAILABLE, self.provider_type
            ) from exc
        if len(vector) != request.expected_dimensions:
            raise ProviderError(ProviderErrorCode.INVALID_REQUEST, self.provider_type)
        estimated_tokens = max(1, len(request.text) // 4)
        return EmbeddingResult(
            chunk_id=request.chunk_id,
            model_alias=selected_model,
            dimensions=len(vector),
            vector=vector,
            provider=self.provider_type.value,
            usage={
                "input_tokens": estimated_tokens,
                "total_tokens": estimated_tokens,
            },
            provenance={"deployment_type": "local"},
        )

    async def list_models(self) -> tuple[ProviderModel, ...]:
        return (
            ProviderModel(
                id=self.default_model,
                capabilities=frozenset({ProviderCapability.EMBEDDINGS}),
            ),
        )

    async def health(self) -> ProviderHealth:
        started = time.monotonic()
        try:
            await asyncio.to_thread(self.warmup)
            return ProviderHealth(True, int((time.monotonic() - started) * 1000))
        except Exception:
            return ProviderHealth(
                False,
                int((time.monotonic() - started) * 1000),
                "local ONNX embedding model is unavailable",
            )
