"""Content extraction, queue, retry, and SSRF regression tests."""

from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.ai.gateway import (
    AIGateway,
    ProviderCapability,
    ProviderError,
    ProviderErrorCode,
    ProviderHealth,
    ProviderLimits,
    ProviderModel,
    ProviderProvenance,
    ProviderType,
    ProviderUsage,
    VisionRequest,
    VisionResponse,
)
from app.config import Settings
from app.database import Base
from app.models import (
    AnalysisStatus,
    Item,
    ItemType,
    ProcessingJob,
    ProcessingStatus,
    User,
)
from app.services.processing import (
    ContentProcessor,
    ProcessingInput,
    ProcessingResult,
    SecureLinkFetcher,
    UnsafeUrlError,
)
from app.services.processing_worker import ProcessingWorker, retry_failed_item
from tests.conftest import FakeStorage
from tests.test_core_api import register_and_login

pytestmark = pytest.mark.asyncio


class MemoryStorage:
    def __init__(self, content: bytes = b"image") -> None:
        self.content = content

    def get_file_bytes(self, _key: str) -> bytes:
        return self.content


class VisionAdapter:
    provider_type = ProviderType.OLLAMA
    capabilities = frozenset({ProviderCapability.VISION})
    limits = ProviderLimits(maximum_attempts=1)
    deployment_type = "local"

    def __init__(
        self, *, fail: bool = False, response_text: str | None = None
    ) -> None:
        self.fail = fail
        self.response_text = response_text or (
            '{"description":"A calendar on a desk","objects":["calendar","desk"],'
            '"suggested_tags":["planning"]}'
        )
        self.request: VisionRequest | None = None

    async def vision(self, request: VisionRequest) -> VisionResponse:
        self.request = request
        if self.fail:
            raise ProviderError(ProviderErrorCode.TIMEOUT, self.provider_type)
        return VisionResponse(
            text=self.response_text,
            usage=ProviderUsage(),
            provenance=ProviderProvenance(self.provider_type, request.model),
        )

    async def enrich(self, *_args, **_kwargs):
        raise AssertionError("not used")

    async def embed(self, *_args, **_kwargs):
        raise AssertionError("not used")

    async def rerank(self, *_args, **_kwargs):
        raise AssertionError("not used")

    async def list_models(self) -> tuple[ProviderModel, ...]:
        return ()

    async def health(self) -> ProviderHealth:
        return ProviderHealth(True)


async def public_resolver(hostname: str) -> list[str]:
    assert hostname == "example.com"
    return ["93.184.216.34"]


async def test_secure_link_metadata_and_readable_text_extraction() -> None:
    html = b"""
    <html><head><title>Fallback title</title>
    <meta property="og:title" content="Reliable Systems">
    <meta name="description" content="A practical guide">
    <meta name="author" content="A. Engineer"></head>
    <body><nav>Noise</nav><article><h1>Reliable Systems</h1>
    <p>Retries need idempotency and bounded exponential backoff.</p></article></body></html>
    """
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "text/html"},
                content=html,
                request=request,
            )
        )
    )
    fetcher = SecureLinkFetcher(client=client, resolver=public_resolver)
    processor = ContentProcessor(MemoryStorage(), fetcher=fetcher)  # type: ignore[arg-type]
    result = await processor.process(
        ProcessingInput("item-1", ItemType.LINK, "https://example.com/guide", [])
    )
    await client.aclose()

    assert result.title == "Reliable Systems"
    assert result.description == "A practical guide"
    assert result.author == "A. Engineer"
    assert "bounded exponential backoff" in (result.extracted_text or "")
    assert "Noise" not in (result.extracted_text or "")
    assert result.metadata["resolved_url"] == "https://example.com/guide"


async def test_link_fetcher_rejects_private_network_targets() -> None:
    fetcher = SecureLinkFetcher()
    with pytest.raises(UnsafeUrlError, match="non-public"):
        await fetcher._validate("http://127.0.0.1/internal")


async def test_screenshot_ocr_is_normalized_and_language_detected() -> None:
    from io import BytesIO

    from PIL import Image

    output = BytesIO()
    Image.new("RGB", (4, 4), "white").save(output, format="PNG")
    processor = ContentProcessor(
        MemoryStorage(output.getvalue()),  # type: ignore[arg-type]
        ocr=lambda _image: "Bonjour   tout le monde.\n\nCeci est un texte en francais.",
    )
    result = await processor.process(
        ProcessingInput("item-1", ItemType.SCREENSHOT, None, ["image.png"])
    )

    assert result.extracted_text == (
        "Bonjour tout le monde.\nCeci est un texte en francais."
    )
    assert result.normalized_text == result.extracted_text.casefold()
    assert result.language == "fr"
    assert result.metadata["ocr_engine"] == "tesseract"
    assert result.visual_description is None
    assert result.metadata["image_analysis"]["vision"]["status"] == "disabled"


async def test_screenshot_applies_exif_orientation_and_bounds_preprocessing() -> None:
    from io import BytesIO
    from PIL import Image

    output = BytesIO()
    image = Image.new("RGB", (2000, 1200), "white")
    exif = Image.Exif()
    exif[274] = 6
    image.save(output, format="JPEG", exif=exif)
    observed_size: list[tuple[int, int]] = []
    processor = ContentProcessor(
        MemoryStorage(output.getvalue()),  # type: ignore[arg-type]
        ocr=lambda value: observed_size.append(value.size) or "oriented text",
    )
    await processor.extract(
        ProcessingInput("item-orientation", ItemType.SCREENSHOT, None, ["image.jpg"])
    )

    assert observed_size == [(960, 1600)]


async def test_local_vision_separates_ocr_and_suggests_tags(
) -> None:
    from io import BytesIO
    from PIL import Image

    output = BytesIO()
    Image.new("RGB", (10, 10), "white").save(output, format="PNG")
    settings = Settings(
        database_url="sqlite+aiosqlite://",
        ollama_base_url="http://ollama:11434",
        ai_vision_route="ollama:moondream:1.8b",
        ai_cross_provider_fallback_enabled=True,
        ai_vision_fallback_routes=["openrouter:cloud-model"],
    )
    adapter = VisionAdapter()
    processor = ContentProcessor(
        MemoryStorage(output.getvalue()),  # type: ignore[arg-type]
        settings=settings,
        ai_gateway=AIGateway([adapter]),
        ocr=lambda _image: "Printed OCR only",
    )
    result = await processor.process(
        ProcessingInput("item-vision", ItemType.SCREENSHOT, None, ["image.png"])
    )

    assert adapter.request is not None
    assert adapter.request.model == "moondream:1.8b"
    assert adapter.request.media_type == "image/jpeg"
    assert result.extracted_text == "Printed OCR only"
    assert result.visual_description == "A calendar on a desk"
    assert result.metadata["image_analysis"]["objects"] == ["calendar", "desk"]
    assert result.metadata["enrichment"]["suggested_tags"] == ["planning"]
    assert result.enrichment_errors == ()


async def test_malformed_vision_response_degrades_without_losing_ocr() -> None:
    from io import BytesIO
    from PIL import Image

    output = BytesIO()
    Image.new("RGB", (10, 10), "white").save(output, format="PNG")
    processor = ContentProcessor(
        MemoryStorage(output.getvalue()),  # type: ignore[arg-type]
        settings=Settings(
            database_url="sqlite+aiosqlite://",
            ollama_base_url="http://ollama:11434",
            ai_vision_route="ollama:moondream:1.8b",
        ),
        ai_gateway=AIGateway(
            [VisionAdapter(response_text="not valid JSON")]
        ),
        ocr=lambda _image: "OCR remains available",
    )
    result = await processor.process(
        ProcessingInput("item-malformed", ItemType.SCREENSHOT, None, ["image.png"])
    )

    assert result.extracted_text == "OCR remains available"
    assert result.visual_description is None
    assert result.enrichment_errors == ("image_vision_failed",)


async def test_vision_success_preserves_description_when_ocr_fails() -> None:
    from io import BytesIO
    from PIL import Image

    output = BytesIO()
    Image.new("RGB", (10, 10), "white").save(output, format="PNG")

    def failing_ocr(_image: Image.Image) -> str:
        raise RuntimeError("Tesseract unavailable")

    processor = ContentProcessor(
        MemoryStorage(output.getvalue()),  # type: ignore[arg-type]
        settings=Settings(
            database_url="sqlite+aiosqlite://",
            ollama_base_url="http://ollama:11434",
            ai_vision_route="ollama:moondream:1.8b",
        ),
        ai_gateway=AIGateway([VisionAdapter()]),
        ocr=failing_ocr,
    )
    result = await processor.process(
        ProcessingInput("item-vision-only", ItemType.SCREENSHOT, None, ["image.png"])
    )

    assert result.extracted_text is None
    assert result.visual_description == "A calendar on a desk"
    assert result.enrichment_errors == ("image_ocr_failed",)


async def test_vision_failure_preserves_ocr_and_marks_analysis_degraded() -> None:
    from io import BytesIO
    from PIL import Image

    output = BytesIO()
    Image.new("RGB", (10, 10), "white").save(output, format="PNG")
    adapter = VisionAdapter(fail=True)
    processor = ContentProcessor(
        MemoryStorage(output.getvalue()),  # type: ignore[arg-type]
        settings=Settings(
            database_url="sqlite+aiosqlite://",
            ollama_base_url="http://ollama:11434",
            ai_vision_route="ollama:moondream:1.8b",
        ),
        ai_gateway=AIGateway([adapter]),
        ocr=lambda _image: "OCR survives provider timeout",
    )
    result = await processor.process(
        ProcessingInput("item-partial", ItemType.SCREENSHOT, None, ["image.png"])
    )

    assert result.extracted_text == "OCR survives provider timeout"
    assert result.visual_description is None
    assert result.enrichment_errors == ("image_vision_failed",)


class SuccessfulProcessor:
    async def process(self, _value: ProcessingInput) -> ProcessingResult:
        return ProcessingResult(
            title="Automatically extracted title",
            description="Automatically extracted description",
            extracted_text="OCR makes screenshots searchable",
            normalized_text="ocr makes screenshots searchable",
            language="en",
        )


class FailingProcessor:
    async def process(self, _value: ProcessingInput) -> ProcessingResult:
        raise RuntimeError("OCR executable unavailable")


async def processing_database(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'worker.db'}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with factory() as session:
        user = User(id="user-1", email="worker@example.com", hashed_password="hash")
        item = Item(
            id="item-1",
            user_id=user.id,
            type=ItemType.SCREENSHOT,
            title="User-provided title",
            description="User-provided description",
            processing_status=ProcessingStatus.PENDING,
        )
        session.add_all(
            [user, item, ProcessingJob(id="job-1", item_id=item.id, kind="screenshot")]
        )
        await session.commit()
    return engine, factory


async def test_worker_completes_and_indexes_extracted_content(tmp_path: Path) -> None:
    engine, factory = await processing_database(tmp_path)
    worker = ProcessingWorker(factory, SuccessfulProcessor())  # type: ignore[arg-type]
    assert await worker.run_once() is True
    assert await worker.run_once() is False
    async with factory() as session:
        item = await session.get(Item, "item-1")
        job = await session.get(ProcessingJob, "job-1")
        assert item and item.processing_status == ProcessingStatus.READY
        assert item.title == "User-provided title"
        assert item.description == "User-provided description"
        assert item.extracted_text == "OCR makes screenshots searchable"
        assert item.analysis_status == AnalysisStatus.ANALYZED
        assert item.analysis_error is None
        assert item.analysis_completed_at is not None
        assert item.item_metadata["analysis"]["engine"] == "processing_worker"
        assert item.revision == 2
        assert job and job.status == "completed" and job.completed_at is not None
    await engine.dispose()


async def test_exhausted_job_can_be_requeued(tmp_path: Path) -> None:
    engine, factory = await processing_database(tmp_path)
    async with factory() as session:
        job = await session.get(ProcessingJob, "job-1")
        assert job
        job.max_attempts = 1
        await session.commit()
    worker = ProcessingWorker(factory, FailingProcessor())  # type: ignore[arg-type]
    assert await worker.run_once() is True
    async with factory() as session:
        item = await session.get(Item, "item-1")
        job = await session.get(ProcessingJob, "job-1")
        assert item and item.processing_status == ProcessingStatus.FAILED
        assert item.processing_error == "OCR executable unavailable"
        assert item.analysis_status == AnalysisStatus.FAILED
        assert item.analysis_error == "OCR executable unavailable"
        assert job and job.status == "failed"
        await retry_failed_item(session, item)
        await session.commit()
        assert (
            await session.scalar(select(func.count()).select_from(ProcessingJob)) == 2
        )
        assert item.processing_status == ProcessingStatus.PENDING
        assert item.analysis_status == AnalysisStatus.PENDING
        assert item.analysis_error is None
    await engine.dispose()


async def test_capture_enqueues_processing_and_rejects_duplicate_retry(
    api_client: tuple[AsyncClient, FakeStorage],
) -> None:
    client, _storage = api_client
    _user, headers = await register_and_login(client, "processing-api@example.com")
    captured = await client.post(
        "/api/v1/items",
        json={"type": "link", "url": "https://example.com/queued"},
        headers=headers,
    )
    assert captured.status_code == 201
    assert captured.json()["processing_status"] == "pending"
    retry = await client.post(
        f"/api/v1/items/{captured.json()['id']}/processing/retry", headers=headers
    )
    assert retry.status_code == 409
    assert retry.json()["error"]["message"] == "Item processing is already queued"


async def test_processing_settings_have_bounded_defaults() -> None:
    settings = Settings(database_url="sqlite+aiosqlite://")
    assert settings.processing_max_attempts == 3
    assert settings.processing_fetch_max_bytes == 5 * 1024 * 1024
