"""Versioned Item API schemas."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.models import AnalysisStatus, ItemType, ProcessingStatus


class TagReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    color: str


class AssetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    mime_type: str
    size_bytes: int
    original_filename: str | None = None
    sha256: str | None = None
    width: int | None = None
    height: int | None = None
    created_at: datetime


class SearchMatchResponse(BaseModel):
    score: float
    reasons: list[str]
    snippet: str | None = None
    semantic_score: float | None = None


class ItemCreate(BaseModel):
    """Capture payload. A supplied UUID makes offline capture idempotent."""

    id: UUID | None = None
    type: ItemType
    url: AnyHttpUrl | None = None
    raw_text: str | None = Field(default=None, max_length=1_000_000)
    title: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=20_000)
    notes: str | None = Field(default=None, max_length=100_000)
    source: str | None = Field(default=None, max_length=100)
    category_id: UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=50)
    metadata: dict[str, Any] | None = None
    created_at: datetime | None = None

    @field_validator("raw_text", "title", "description", "notes", "source")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, tags: list[str]) -> list[str]:
        normalized = {tag.strip().lower() for tag in tags if tag.strip()}
        if any(len(tag) > 50 for tag in normalized):
            raise ValueError("tag names must be 50 characters or fewer")
        return sorted(normalized)

    @model_validator(mode="after")
    def require_variant_content(self) -> "ItemCreate":
        if self.type == ItemType.LINK and self.url is None:
            raise ValueError("url is required for link items")
        if self.type == ItemType.TEXT and self.raw_text is None:
            raise ValueError("raw_text is required for text items")
        return self


class ItemUpdate(BaseModel):
    expected_revision: int | None = Field(default=None, ge=1)
    url: AnyHttpUrl | None = None
    raw_text: str | None = Field(default=None, max_length=1_000_000)
    title: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=20_000)
    notes: str | None = Field(default=None, max_length=100_000)
    source: str | None = Field(default=None, max_length=100)
    category_id: UUID | None = None
    tags: list[str] | None = Field(default=None, max_length=50)
    is_favorite: bool | None = None
    is_archived: bool | None = None

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, tags: list[str] | None) -> list[str] | None:
        if tags is None:
            return None
        normalized = {tag.strip().lower() for tag in tags if tag.strip()}
        if any(len(tag) > 50 for tag in normalized):
            raise ValueError("tag names must be 50 characters or fewer")
        return sorted(normalized)


class ItemResponse(BaseModel):
    id: str
    user_id: str
    type: ItemType
    url: str | None
    raw_text: str | None
    title: str | None
    description: str | None
    notes: str | None
    source: str | None
    source_domain: str | None
    author: str | None
    published_at: datetime | None
    favicon_url: str | None
    extracted_text: str | None
    visual_description: str | None = None
    language: str | None
    summary: str | None
    summary_attribution: str | None = None
    metadata: dict[str, Any] | None
    processing_status: ProcessingStatus
    processing_error: str | None
    analysis_status: AnalysisStatus
    analysis_error: str | None
    analysis_version: int
    analysis_requested_at: datetime | None
    analysis_started_at: datetime | None
    analysis_completed_at: datetime | None
    category_id: str | None
    tags: list[TagReference]
    assets: list[AssetResponse]
    is_favorite: bool
    is_archived: bool
    read_count: int
    last_visited_at: datetime | None
    revision: int
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    search_match: SearchMatchResponse | None = None


class ItemListResponse(BaseModel):
    items: list[ItemResponse]
    next_cursor: str | None = None
    has_more: bool
    limit: int


class MemoryMatchResponse(BaseModel):
    item: ItemResponse
    score: float
    reasons: list[str]
    semantic_score: float | None = None


class DuplicateMatchResponse(MemoryMatchResponse):
    duplicate_kind: Literal["exact_url", "exact_content", "near_semantic"]


class ResurfacingPage(BaseModel):
    items: list[MemoryMatchResponse]
    generated_at: datetime


class RecallQuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        return " ".join(value.split())


class RecallCitationResponse(BaseModel):
    citation_id: int
    item_id: str
    title: str | None
    passage: str


class RecallClaimResponse(BaseModel):
    text: str
    citation_ids: list[int]


class GroundedRecallResponse(BaseModel):
    answer: str
    claims: list[RecallClaimResponse]
    citations: list[RecallCitationResponse]
    insufficient_evidence: bool
    provider: str | None = None
    model: str | None = None
    latency_ms: int | None = None


class MemoryFeedbackRequest(BaseModel):
    action: Literal["dismiss", "pin", "useful", "undo"]
    client_id: str = Field(min_length=1, max_length=100)
    reverses_id: str | None = None

    @model_validator(mode="after")
    def validate_undo(self) -> "MemoryFeedbackRequest":
        if (self.action == "undo") != bool(self.reverses_id):
            raise ValueError("undo requires reverses_id and other actions forbid it")
        return self


class MemoryFeedbackResponse(BaseModel):
    id: str
    item_id: str
    action: str
    reverses_id: str | None
    created_at: datetime


class EnrichmentRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    item_id: str
    ai_run_id: str | None
    analysis_version: int
    schema_version: int
    taxonomy_version: int
    summary: str | None
    detailed_summary: str | None
    topics: list[str]
    suggested_tags: list[str]
    classification: str | None
    entities: list[str]
    key_phrases: list[str]
    content_language: str | None
    confidence: float | None
    warnings: list[str]
    provider: str
    model: str | None
    prompt_version: str
    content_hash: str
    field_provenance: dict[str, Any]
    generated_at: datetime


class ItemChangesResponse(BaseModel):
    items: list[ItemResponse]
    next_cursor: str | None = None
    has_more: bool
    server_time: datetime


class ItemMutationResponse(BaseModel):
    id: str
    revision: int
    updated_at: datetime


class ItemStats(BaseModel):
    total_items: int
    active_items: int
    favorite_items: int
    archived_items: int
    pending_processing: int
    failed_processing: int
    pending_analysis: int
    failed_analysis: int
    by_type: dict[ItemType, int]


class ProcessingStateResponse(BaseModel):
    item_id: str
    status: ProcessingStatus
    error: str | None
    updated_at: datetime
