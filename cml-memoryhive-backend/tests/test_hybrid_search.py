"""Owner-scoped hybrid API ranking, explanations, filters, and degradation."""

from dataclasses import dataclass, field

import pytest
from sqlalchemy import select

from app.ai.budgets import DatabaseBudgetGuard
from app.ai.contracts import (
    EmbeddingRequest,
    EmbeddingResult,
    RerankCandidate,
    RerankRequest,
    RerankResult,
)
from app.ai.gateway import AIGateway, ProviderCapability, ProviderLimits, ProviderType
from app.ai.reranking import RerankingPipeline
from app.api.v1.items import _clean_search_snippet, _text_match_condition
from app.config import Settings
from app.models import AIUsageEvent, DocumentChunk, EmbeddingIndex, Item, ItemEmbedding
from tests.test_core_api import register_and_login

pytestmark = pytest.mark.asyncio


@dataclass
class QueryAdapter:
    provider_type: ProviderType = ProviderType.OLLAMA
    capabilities: frozenset[ProviderCapability] = frozenset(
        {ProviderCapability.EMBEDDINGS, ProviderCapability.RERANKING}
    )
    limits: ProviderLimits = ProviderLimits(maximum_attempts=1)
    calls: list[str] = field(default_factory=list)
    rerank_calls: list[str] = field(default_factory=list)

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        self.calls.append(request.text)
        return EmbeddingResult(
            request.chunk_id,
            request.model_alias,
            request.expected_dimensions,
            [1.0, 0.0, 0.0],
            self.provider_type.value,
        )

    async def rerank(self, request: RerankRequest) -> RerankResult:
        self.rerank_calls.append(request.query)
        return RerankResult(
            [candidate.item_id for candidate in reversed(request.candidates)],
            request.model_alias,
            self.provider_type.value,
            {"input_tokens": 8, "output_tokens": 2, "total_tokens": 10},
        )


async def capture(client, headers, *, title: str, text: str, source: str = "notes"):
    response = await client.post(
        "/api/v1/items",
        headers=headers,
        json={"type": "text", "title": title, "raw_text": text, "source": source},
    )
    assert response.status_code == 201
    return response.json()


async def test_hybrid_search_fuses_exact_and_semantic_results_without_tenant_leakage(
    api_client_with_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _storage, factory = api_client_with_db
    owner, headers = await register_and_login(client, "hybrid-owner@example.com")
    other, other_headers = await register_and_login(client, "hybrid-other@example.com")
    exact = await capture(
        client,
        headers,
        title="jobs surviving restarts",
        text="An exact phrase reference.",
    )
    semantic = await capture(
        client,
        headers,
        title="Durable orchestration",
        text="Stateful execution continues safely after process failure.",
        source="research",
    )
    unrelated = await capture(
        client, headers, title="Cooking", text="A sourdough bread recipe."
    )
    foreign = await capture(
        client,
        other_headers,
        title="Private foreign memory",
        text="Never expose this content.",
    )
    async with factory() as session:
        index = EmbeddingIndex(
            provider="ollama",
            model="embed-v1",
            dimensions=3,
            normalization="l2",
            version=1,
        )
        session.add(index)
        await session.flush()
        for record, user_id, vector in (
            (exact, owner["id"], [0.0, 1.0, 0.0]),
            (semantic, owner["id"], [1.0, 0.0, 0.0]),
            (unrelated, owner["id"], [0.0, 1.0, 0.0]),
            (foreign, other["id"], [1.0, 0.0, 0.0]),
        ):
            item = await session.get(Item, record["id"])
            assert item is not None
            item.extracted_text = record["raw_text"]
            chunk = DocumentChunk(
                chunk_key=f"{record['id']}:0:semantic",
                user_id=user_id,
                item_id=record["id"],
                analysis_version=1,
                ordinal=0,
                text=record["raw_text"],
                start_offset=0,
                end_offset=len(record["raw_text"]),
                content_hash=f"hash-{record['id']}",
            )
            session.add(chunk)
            session.add(
                ItemEmbedding(
                    user_id=user_id,
                    item_id=record["id"],
                    analysis_version=1,
                    chunk_id=chunk.chunk_key,
                    index_id=index.id,
                    provider="ollama",
                    model="embed-v1",
                    dimensions=3,
                    normalization="l2",
                    index_version=1,
                    vector=vector,
                    content_hash=chunk.content_hash,
                )
            )
        await session.commit()

    adapter = QueryAdapter()
    configured = Settings(
        database_url="sqlite+aiosqlite://",
        ollama_base_url="http://localhost:11434",
        ollama_embedding_model="embed-v1",
        ai_embeddings_route="ollama:embed-v1",
        ai_embedding_dimensions=3,
        ai_search_semantic_threshold=0.5,
    )
    from app.api.v1 import items as items_api

    monkeypatch.setattr(items_api, "get_settings", lambda: configured)
    monkeypatch.setattr(
        items_api, "build_ai_gateway", lambda _settings: AIGateway([adapter])
    )

    response = await client.get(
        "/api/v1/items", params={"q": "jobs surviving restarts"}, headers=headers
    )
    assert response.status_code == 200
    results = response.json()["items"]
    assert [record["id"] for record in results] == [exact["id"], semantic["id"]]
    assert results[0]["search_match"]["reasons"] == ["exact"]
    assert "semantic" in results[1]["search_match"]["reasons"]
    assert "Stateful execution" in results[1]["search_match"]["snippet"]
    assert foreign["id"] not in {record["id"] for record in results}
    assert adapter.calls == ["jobs surviving restarts"]

    filtered = await client.get(
        "/api/v1/items",
        params={"q": "jobs surviving restarts", "source": "research"},
        headers=headers,
    )
    assert [record["id"] for record in filtered.json()["items"]] == [semantic["id"]]

    shadow = configured.model_copy(
        update={"ai_hybrid_search_enabled": False, "ai_search_shadow_enabled": True}
    )
    monkeypatch.setattr(items_api, "get_settings", lambda: shadow)
    shadow_response = await client.get(
        "/api/v1/items", params={"q": "jobs surviving restarts"}, headers=headers
    )
    assert shadow_response.status_code == 200
    assert [record["id"] for record in shadow_response.json()["items"]] == [exact["id"]]
    assert adapter.calls[-1] == "jobs surviving restarts"


async def test_search_remains_keyword_only_when_ai_is_disabled(
    api_client_with_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _storage, _factory = api_client_with_db
    _owner, headers = await register_and_login(client, "keyword-only@example.com")
    exact = await capture(
        client,
        headers,
        title="invoice ACME-1042",
        text="Exact identifiers remain searchable offline.",
    )
    from app.api.v1 import items as items_api

    monkeypatch.setattr(
        items_api,
        "get_settings",
        lambda: Settings(database_url="sqlite+aiosqlite://"),
    )
    response = await client.get(
        "/api/v1/items", params={"q": "ACME-1042"}, headers=headers
    )
    assert response.status_code == 200
    assert [record["id"] for record in response.json()["items"]] == [exact["id"]]
    assert "exact" in response.json()["items"][0]["search_match"]["reasons"]


async def test_caption_only_keyword_search_remains_owner_scoped(
    api_client_with_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _storage, factory = api_client_with_db
    _owner, headers = await register_and_login(client, "caption-owner@example.com")
    _other, other_headers = await register_and_login(
        client, "caption-other@example.com"
    )
    own = await capture(client, headers, title="Capture", text="unrelated OCR")
    foreign = await capture(
        client, other_headers, title="Capture", text="unrelated OCR"
    )
    async with factory() as session:
        own_item = await session.get(Item, own["id"])
        foreign_item = await session.get(Item, foreign["id"])
        assert own_item is not None and foreign_item is not None
        own_item.visual_description = "blue heron beside the river"
        foreign_item.visual_description = "orange fox in the forest"
        await session.commit()
    from app.api.v1 import items as items_api

    monkeypatch.setattr(
        items_api, "get_settings", lambda: Settings(database_url="sqlite+aiosqlite://")
    )
    response = await client.get(
        "/api/v1/items", params={"q": "blue heron"}, headers=headers
    )
    assert response.status_code == 200
    assert [record["id"] for record in response.json()["items"]] == [own["id"]]
    assert any(
        column is Item.visual_description
        for column in _text_match_condition("blue heron")[0]
    )


async def test_optional_reranking_is_candidate_bounded_and_cost_recorded(
    api_client_with_db,
) -> None:
    client, _storage, factory = api_client_with_db
    user, _headers = await register_and_login(client, "rerank-budget@example.com")
    adapter = QueryAdapter()
    configured = Settings(
        database_url="sqlite+aiosqlite://",
        ollama_base_url="http://localhost:11434",
        ai_reranking_route="ollama:rerank-v1",
        ai_rerank_candidate_limit=2,
        ai_rerank_latency_budget_ms=100,
    )
    result = await RerankingPipeline(
        factory,
        AIGateway([adapter]),
        configured,
        DatabaseBudgetGuard(factory, configured),
    ).rerank(
        "durable recovery",
        [
            RerankCandidate("one", "first"),
            RerankCandidate("two", "second"),
            RerankCandidate("three", "must be outside the bounded request"),
        ],
        user_id=user["id"],
    )

    assert result == ("two", "one")
    assert adapter.rerank_calls == ["durable recovery"]
    async with factory() as session:
        usage = await session.scalar(
            select(AIUsageEvent).where(AIUsageEvent.task == "reranking")
        )
    assert usage is not None
    assert usage.status == "completed"
    assert usage.total_tokens == 10


async def test_clean_search_snippet_strips_internal_context_block() -> None:
    raw = (
        "You can hit the gym hard, eat clean.\n\n"
        "Context:\nTitle: Thought\nSummary: You can hit the gym hard, eat clean."
    )
    assert _clean_search_snippet(raw) == "You can hit the gym hard, eat clean."
    assert _clean_search_snippet("Context:\nTitle: Thought") is None
    assert _clean_search_snippet("Title: qr") is None
    assert _clean_search_snippet(None) is None
