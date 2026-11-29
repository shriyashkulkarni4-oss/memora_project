"""Tests for local ONNX embeddings and metadata-context semantic chunking."""

from unittest.mock import patch

import pytest

from app.ai.contracts import (
    EmbeddingRequest,
    ExtractedDocument,
    build_item_context_text,
    chunk_document,
)
from app.ai.factory import build_ai_gateway
from app.ai.gateway import ProviderCapability, ProviderError, ProviderType
from app.ai.policy import AITask, resolve_task_policy
from app.ai.providers import local_embeddings
from app.config import Settings


class StubFastEmbedModel:
    def query_embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.25, 0.5, 0.75] for _ in texts]

    def passage_embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.5, 0.25, 0.75] for _ in texts]


@pytest.mark.asyncio
async def test_local_embedding_provider_policy_is_non_external_and_routes() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite://",
        local_embeddings_enabled=True,
        local_embedding_model="BAAI/bge-small-en-v1.5",
        ai_embeddings_route="local:BAAI/bge-small-en-v1.5",
        ai_embedding_dimensions=3,
        ai_external_content_allowed=False,
    )
    gateway = build_ai_gateway(settings)
    decision = resolve_task_policy(
        settings,
        gateway,
        AITask.EMBEDDINGS,
        external_allowed_for_user=False,
    )
    assert decision.primary is not None
    assert decision.primary.provider == ProviderType.LOCAL
    assert decision.primary.model == "BAAI/bge-small-en-v1.5"
    assert decision.primary.external is False

    adapter = gateway.adapters[ProviderType.LOCAL]
    assert ProviderCapability.EMBEDDINGS in adapter.capabilities


@pytest.mark.asyncio
async def test_local_embedding_adapter_embeds_queries_and_passages() -> None:
    local_embeddings._MODEL_CACHE.clear()
    with patch.object(
        local_embeddings, "_load_text_embedding", return_value=StubFastEmbedModel()
    ):
        adapter = local_embeddings.LocalEmbeddingAdapter(
            default_model="BAAI/bge-small-en-v1.5"
        )
        passage = await adapter.embed(
            EmbeddingRequest(
                chunk_id="item-1:0:hash",
                text="Quote about discipline",
                model_alias="BAAI/bge-small-en-v1.5",
                expected_dimensions=3,
            )
        )
        query = await adapter.embed(
            EmbeddingRequest(
                chunk_id="query:123",
                text="motivational quote",
                model_alias="BAAI/bge-small-en-v1.5",
                expected_dimensions=3,
            )
        )
        assert passage.vector == (0.5, 0.25, 0.75)
        assert query.vector == (0.25, 0.5, 0.75)

        with pytest.raises(ProviderError):
            await adapter.embed(
                EmbeddingRequest(
                    chunk_id="query:123",
                    text="mismatch",
                    model_alias="BAAI/bge-small-en-v1.5",
                    expected_dimensions=4,
                )
            )


def test_chunk_document_indexes_context_when_ocr_is_empty() -> None:
    context = build_item_context_text(
        title="Beach sunset photo",
        notes="Family trip with dad",
        tags=["family", "vacation"],
    )
    assert context is not None
    doc = ExtractedDocument(
        item_id="photo-1",
        analysis_version=1,
        context_text=context,
    )
    chunks = chunk_document(doc, maximum_characters=500, overlap=50)
    assert len(chunks) == 1
    assert "Beach sunset photo" in chunks[0].text
    assert "Family trip with dad" in chunks[0].text
    assert "family, vacation" in chunks[0].text
