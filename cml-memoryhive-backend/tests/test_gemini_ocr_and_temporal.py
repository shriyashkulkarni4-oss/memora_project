"""Tests for Gemini multimodal OCR/document/link extraction and Temporal dispatch."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from PIL import Image
from pypdf import PdfWriter

from app.ai.contracts import EnrichmentRequest, ExtractionInput
from app.ai.factory import build_ai_gateway
from app.ai.gateway import (
    ProviderCapability,
    ProviderError,
    ProviderErrorCode,
    ProviderType,
    VisionRequest,
)
from app.ai.policy import AITask, resolve_task_policy
from app.ai.providers.gemini import GeminiAdapter
from app.config import Settings
from app.models import AnalysisStatus, ItemType, ProcessingStatus
from app.services.processing import ContentProcessor, SecureLinkFetcher
from tests.conftest import isolated_api_client
from tests.test_core_api import register_and_login

pytestmark = pytest.mark.asyncio


class MemoryStorage:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def get_file_bytes(self, _key: str) -> bytes:
        return self.content


def _png_bytes() -> bytes:
    image = Image.new("RGB", (64, 64), color=(240, 240, 240))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def _gemini_settings(**overrides: object) -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite://",
        gemini_enabled=True,
        gemini_api_key="test-gemini-key",
        gemini_model="gemini-3.6-flash",
        **overrides,
    )


async def test_gemini_adapter_vision_enrich_and_errors() -> None:
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        assert request.headers.get("x-goog-api-key") == "test-gemini-key"
        body = json.loads(request.content.decode("utf-8"))
        if body.get("generationConfig", {}).get("responseMimeType") == "application/json":
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "summary": "Gemini summary.",
                                                "detailed_summary": None,
                                                "topics": ["ocr"],
                                                "suggested_tags": ["gemini", "ocr"],
                                                "classification": "note",
                                                "entities": ["Gemini"],
                                                "key_phrases": ["extracted text"],
                                                "content_language": "en",
                                                "confidence": 0.9,
                                                "warnings": [],
                                            }
                                        )
                                    }
                                ]
                            },
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 12,
                        "candidatesTokenCount": 20,
                        "totalTokenCount": 32,
                    },
                },
                request=request,
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [{"text": "Extracted text from Gemini"}]
                        },
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 5,
                    "totalTokenCount": 15,
                },
            },
            request=request,
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="test-gemini-key", client=client)

    vision_res = await adapter.vision(
        VisionRequest(
            item_id="item-1",
            media_type="image/png",
            content=_png_bytes(),
            prompt="Extract text",
        )
    )
    assert vision_res.text == "Extracted text from Gemini"
    assert vision_res.usage.total_tokens == 15
    assert vision_res.provenance.provider == ProviderType.GEMINI

    enrich_res = await adapter.enrich(
        EnrichmentRequest(
            item_id="item-1",
            analysis_version=1,
            text="Extracted text from Gemini",
        )
    )
    assert enrich_res.enrichment.summary == "Gemini summary."
    assert enrich_res.enrichment.suggested_tags == ("gemini", "ocr")
    assert len(seen_paths) == 2

    # Safety refusal maps to CONTENT_REFUSAL
    refusal_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={"candidates": [{"finishReason": "SAFETY"}]},
                request=req,
            )
        )
    )
    refusal_adapter = GeminiAdapter(api_key="test-gemini-key", client=refusal_client)
    with pytest.raises(ProviderError) as exc_info:
        await refusal_adapter.vision(
            VisionRequest("item-2", "image/png", _png_bytes(), "Extract text")
        )
    assert exc_info.value.code == ProviderErrorCode.CONTENT_REFUSAL


async def test_gemini_policy_and_gateway_wiring() -> None:
    settings = _gemini_settings(ai_vision_route="gemini:gemini-3.6-flash")
    gateway = build_ai_gateway(settings)
    assert ProviderType.GEMINI in gateway.adapters
    assert ProviderCapability.VISION in gateway.adapters[ProviderType.GEMINI].capabilities

    vision_policy = resolve_task_policy(settings, gateway, AITask.VISION)
    assert vision_policy.primary is not None
    assert vision_policy.primary.provider == ProviderType.GEMINI
    assert vision_policy.primary.model == "gemini-3.6-flash"

    enrich_policy = resolve_task_policy(settings, gateway, AITask.ENRICHMENT)
    assert enrich_policy.primary is not None
    assert enrich_policy.primary.provider == ProviderType.GEMINI


async def test_content_processor_runs_ocr_then_sends_ocr_text_to_gemini() -> None:
    seen_enrichment_prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
        assert body["generationConfig"]["maxOutputTokens"] == 4096
        prompt_text = body["contents"][0]["parts"][0]["text"]
        seen_enrichment_prompts.append(prompt_text)
        if "Invoice #1042" in prompt_text:
            summary = "Invoice #1042 total $99.00 summarized by Gemini."
        elif "Quarterly Financial Summary" in prompt_text:
            summary = "Quarterly Financial Summary revenue report from Gemini."
        else:
            summary = "Raw web page text summarized by Gemini."
        payload = {
            "summary": summary,
            "detailed_summary": None,
            "topics": ["summary"],
            "suggested_tags": ["gemini"],
            "classification": "reference",
            "entities": [],
            "key_phrases": [],
            "content_language": "en",
            "confidence": 0.9,
            "warnings": [],
        }
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": json.dumps(payload)}]},
                    }
                ]
            },
            request=request,
        )

    gemini_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _gemini_settings()
    gateway = build_ai_gateway(settings, client=gemini_client)

    # 1. Screenshot: Tesseract OCR extracts text, Gemini summarizes that OCR text
    screenshot_processor = ContentProcessor(
        MemoryStorage(_png_bytes()),  # type: ignore[arg-type]
        settings=settings,
        ocr=lambda _img: "Invoice #1042 Total $99.00",
        ai_gateway=gateway,
    )
    shot_result = await screenshot_processor.process(
        ExtractionInput("shot-1", ItemType.SCREENSHOT, None, ["shots/1.png"])
    )
    assert shot_result.extracted_text == "Invoice #1042 Total $99.00"
    assert shot_result.metadata["ocr_engine"] == "tesseract"
    assert shot_result.metadata["image_analysis"]["ocr"]["status"] == "completed"
    assert shot_result.summary == "Invoice #1042 total $99.00 summarized by Gemini."
    assert shot_result.enrichment_succeeded is True
    assert shot_result.metadata["enrichment"]["provider"] == "gemini"

    # 2. Scanned PDF Document: OCR engine extracts text, Gemini receives OCR text
    pdf_processor = ContentProcessor(
        MemoryStorage(_pdf_bytes()),  # type: ignore[arg-type]
        settings=settings,
        ocr=lambda _img: "Quarterly Financial Summary revenue report for Q3.",
        ai_gateway=gateway,
    )
    pdf_result = await pdf_processor.process(
        ExtractionInput("doc-1", ItemType.DOCUMENT, None, ["docs/report.pdf"])
    )
    assert pdf_result.extracted_text == "Quarterly Financial Summary revenue report for Q3."
    assert pdf_result.metadata["ocr_engine"] == "tesseract"
    assert pdf_result.summary == "Quarterly Financial Summary revenue report from Gemini."
    assert pdf_result.enrichment_succeeded is True
    assert pdf_result.metadata["enrichment"]["provider"] == "gemini"

    # 3. Link: HTML parser extracts text, Gemini receives extracted text
    link_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                headers={"content-type": "text/html"},
                content=b"<html><head><title>Test</title></head><body><p>Raw web page text.</p></body></html>",
                request=req,
            )
        )
    )
    fetcher = SecureLinkFetcher(
        settings=settings,
        client=link_client,
        resolver=AsyncMock(return_value=["93.184.216.34"]),
    )
    link_processor = ContentProcessor(
        MemoryStorage(b""),  # type: ignore[arg-type]
        settings=settings,
        fetcher=fetcher,
        ai_gateway=gateway,
    )
    link_result = await link_processor.process(
        ExtractionInput("link-1", ItemType.LINK, "https://example.com/article", [])
    )
    assert "Raw web page text." in (link_result.extracted_text or "")
    assert link_result.metadata["extraction_engine"] == "html_parser"
    assert link_result.summary == "Raw web page text summarized by Gemini."
    assert len(seen_enrichment_prompts) == 3
    assert "Invoice #1042 Total $99.00" in seen_enrichment_prompts[0]
    assert "Quarterly Financial Summary revenue report for Q3." in seen_enrichment_prompts[1]


async def test_upload_dispatches_temporal_sync_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1 import items as items_api

    dispatched_calls: list[dict[str, object]] = []

    async def fake_dispatch(**kwargs: object) -> bool:
        dispatched_calls.append(kwargs)
        async with session_factory() as session:
            from app.models import Item

            item = await session.get(Item, kwargs["item_id"])
            assert item is not None
            item.extracted_text = "Gemini OCR extracted text from Temporal"
            item.processing_status = ProcessingStatus.READY
            item.analysis_status = AnalysisStatus.ANALYZED
            await session.commit()
        return True

    monkeypatch.setattr(items_api, "dispatch_temporal_analysis", fake_dispatch)
    monkeypatch.setattr(items_api.settings, "temporal_enabled", True)

    async with isolated_api_client(tmp_path) as (client, _storage, session_factory):
        _user, headers = await register_and_login(client, email="temporal@example.com")
        response = await client.post(
            "/api/v1/items/screenshot?sync=true",
            headers=headers,
            files={"file": ("shot.png", _png_bytes(), "image/png")},
        )
        assert response.status_code == 201
        payload = response.json()
        assert len(dispatched_calls) == 1
        assert dispatched_calls[0]["wait_for_completion"] is True
        assert payload["extracted_text"] == "Gemini OCR extracted text from Temporal"
        assert payload["processing_status"] == "ready"
        assert payload["analysis_status"] == "analyzed"
