# Memora Image Processing Implementation Proposal

**Repository:** memora_project  
**Branch:** kaustubh  
**Prepared:** 2026-10-25  
**Scope:** Analysis and proposal only. No feature implementation or tests were run.

## 1. Executive Summary

Memora already supports screenshot upload, MinIO storage, background analysis, Tesseract OCR, versioned analysis records, optional Temporal processing, and keyword plus optional semantic search. Its provider-neutral AI layer defines a vision task, request/response contracts, gateway method and AI_VISION_ROUTE. The gap is that Ollama does not implement vision, screenshot extraction does not invoke the vision task, and semantic chunks contain OCR text only.

Extend the existing screenshot pipeline: retain the original image; apply EXIF correction and bounded OCR preprocessing to an in-memory copy; run Tesseract; optionally call locally routed Ollama moondream:1.8b; persist OCR separately from visual description and objects; index both; and keep image tags pending until explicit user acceptance. Partial failures must not lose the original upload or successful OCR.

A nullable visual_description field and one migration are recommended. Keyword search reads defined Item columns, while semantic chunks are built only from ExtractedDocument.extracted_text. Appending captions to extracted_text contaminates the OCR display. A separate field gives clean display and searchable content.

The shared ChatGPT specification page returned no readable content when inspected. This proposal follows the requirements pasted in the task; no unique claims are made about inaccessible reference content.

## 2. Verified Architecture and Findings

Labels: **Verified** means inspected in repository/task; **Inferred** means recommendation; **Unverified** means not established.

### Repository and application

**Verified:** Root is D:\memory_hive\memora_project, branch kaustubh, tracking origin/kaustubh and ahead by 37 commits. Git status shows modified cml-memoryhive-backend/uv.lock and untracked .vscode/, start.bat, stop.bat. Preserve these. Proposal path was absent at inspection.

**Verified:** FastAPI/SQLAlchemy asyncio backend, PostgreSQL, MinIO/S3 storage, Redis, database worker and optional Temporal; React/Vite web and Expo mobile.

### Upload and processing

**Verified:** cml-memoryhive-backend/app/api/v1/items.py:
- _detected_image_type recognizes PNG, JPEG, GIF, WebP signatures.
- _inspect_image uses Pillow verify, validates real format and records dimensions.
- create_screenshot_item enforces max_upload_size_mb, rejects empty/oversized/invalid/mismatched uploads, stores original bytes, creates a pending Item/Asset and calls request_item_analysis.
- It deletes the just-uploaded object if the database commit fails; this is transaction cleanup, not background-analysis cleanup.
- Existing Item response includes extracted_text, metadata, processing_status and analysis_status.

**Verified:** app/services/processing.py ContentProcessor._screenshot loads asset bytes, calls pytesseract.image_to_string on Pillow image, normalizes output and sets ocr_engine=tesseract. It does not explicitly apply EXIF transpose or contrast preprocessing. Upload validation catches Pillow decompression bombs, but no app-configured pixel cap was found.

**Verified:** app/models/models.py statuses are ProcessingStatus pending/processing/ready/failed/skipped and AnalysisStatus not_analyzed/pending/scheduled/analyzing/analyzed/degraded/failed/skipped. Frontend mirrors these in src/types/api.ts.

**Verified:** app/services/analysis_dispatch.py mark_analysis_pending and retry_item_analysis manage versioned jobs; items.py exposes POST /{item_id}/processing/retry. app/services/analysis.py apply_processing_result merges metadata, preserves user title/description and prior summary on degraded output, records errors/completion, marks processing ready and increments revision.

**Verified:** Temporal workflow app/temporal_pipeline/workflows.py has extract, enrich, embed, persist and index activities. Extraction is 10 minutes with three attempts. app/temporal_pipeline/activities.py checkpoints in ProcessingJob.stage_data. Do not put raw/base64 images in workflow history/checkpoints. app/services/processing_worker.py is the separate database-worker path. Both backends need equivalent behavior.

### AI, tags and frontend

**Verified:** app/ai/policy.py defines AITask.VISION. app/ai/gateway.py defines ProviderCapability.VISION, VisionRequest/VisionResponse and vision routing. app/config.py has ai_vision_route and ai_vision_fallback_routes; .env.example and Compose pass AI_VISION_ROUTE. Factory wires vision-capable Hugging Face.

**Verified:** app/ai/providers/ollama.py currently does text enrichment with POST /api/generate, but does not advertise VISION or implement vision(). Ollama defaults to qwen2.5:3b. app/ai/providers/http.py maps timeout/HTTP errors to provider errors and prevents redirects. Existing config includes ollama_base_url, ollama_enabled, ollama_deployment_type default local, ollama_timeout_seconds=30, provider concurrency/payload limits.

**Externally verified:** Ollama REST /api/generate accepts base64 images, stream=false and JSON schema format; moondream:1.8b is listed as image-capable (~1.7 GB, 2K context). No model download or live call was made. Sources: [Ollama API](https://github.com/ollama/ollama/blob/main/docs/api.md), [moondream model](https://ollama.com/library/moondream%3A1.8b).

**Unverified:** Exact schema compliance, latency and memory of target installed Ollama version/model.

**Verified:** Item has extracted_text, normalized_text, summary and JSON metadata, but no visual_description. EnrichmentRecord stores versioned suggested_tags/topics/confidence/warnings/provider/model/provenance. app/services/analysis.py persist_enrichment_record calls _auto_apply_suggestions, which can apply tags above ai_suggestion_auto_apply_threshold (default 0 disables). Do not mix visual tags into ordinary auto-applying suggestions. app/api/v1/suggestions.py supports pending/accepted/rejected/never and explicit accept applies Item.tags. Preserve manual tags.

**Verified:** Frontend ItemDetailPage.tsx displays OCR/status/enrichment; ItemCard and LibraryPage display processing state; types are src/types/api.ts.

### Runtime

**Verified:** cml-memoryhive-build/runtime/docker-compose.full.yml passes OLLAMA_BASE_URL and AI_VISION_ROUTE to API and DB worker. docker-compose.temporal.yml passes them to API, DB worker and Temporal worker. Neither defines an Ollama service. Backend Dockerfile does not bundle Ollama.

**Inferred:** Native worker commonly reaches Ollama at http://localhost:11434. Docker worker reaching host Ollama commonly uses http://host.docker.internal:11434; Linux may need host-gateway mapping. Same-network Ollama uses service DNS. Keep Ollama externally managed unless approved.

## 3. Search and Indexing Data Flow

**Current verified paths:**
- Keyword search: app/api/v1/items.py _text_match_condition uses title, URL, raw_text, extracted_text, summary, description, notes and source_domain. _rank_search builds PostgreSQL tsvector/websearch_to_tsquery over these.
- Lexical ranking/snippets: app/ai/hybrid_search.py lexical_signals uses title/URL/source/tags/raw_text/extracted_text/summary/description/notes.
- Embedding: app/ai/contracts.py chunk_document consumes only ExtractedDocument.extracted_text. app/ai/embedding_pipeline.py persists DocumentChunk and ItemEmbedding by user/item/version/content hash/index.
- Temporal: app/temporal_pipeline/activities.py embed_item_activity calls EmbeddingPipeline; backfill is in embedding_pipeline.backfill_embeddings and Temporal backfill activity.
- Hybrid ownership: items.py _rank_search filters ItemEmbedding by user/index and DocumentChunk by user/key, ignores vectors whose analysis_version is stale, and starts from an owner-scoped Item query.

**Proposed (Inferred):** Add nullable Item.visual_description Text and include it in ItemResponse. Keep extracted_text OCR-only. Add description to items.py lexical/tsvector search and hybrid_search lexical ranking/snippets. Extend extraction checkpoint and chunk_document input so semantic chunks contain labeled OCR and visual sections. Update backfill. Include visual description in hashes; keep current-version checks and user filters. Store objects in metadata and optionally include their labels in searchable description input. A nullable column is clearer than dialect-dependent JSON search and avoids OCR pollution. Migration approval required.

## 4. Proposed Architecture and Data Contracts

Flow:
    Screenshot API -> save original MinIO asset -> create pending item/job
    Worker/activity -> read source -> EXIF transpose -> bounded copy
    OCR preprocessing -> Tesseract
    Optional local AI_VISION_ROUTE -> Ollama vision
    Persist OCR, description, objects, suggestions and stage provenance
    Semantic pipeline -> labeled OCR plus caption chunks
    Keyword/hybrid search -> OCR and caption fields

Keep POST /api/v1/items/screenshot request unchanged. Add nullable visual_description to ItemResponse. Store other results under metadata.image_analysis, for example:

    {
      "image_analysis": {
        "schema_version": 1,
        "objects": ["calendar", "meeting reminder"],
        "suggested_tags": ["calendar", "meeting"],
        "ocr": {"status": "completed", "engine": "tesseract"},
        "vision": {"status": "completed", "provider": "ollama", "model": "moondream:1.8b"},
        "warnings": []
      }
    }

Expose image tags as source-aware pending suggestions or keep them in metadata until UI/API supports that. Never auto-apply them; explicit acceptance adds Item.tags.

Ollama request: POST {OLLAMA_BASE_URL}/api/generate with explicit vision model, short prompt, images containing one bounded base64 image, stream=false, JSON-schema format if target version supports it, keep_alive and deterministic options where supported. Validate envelope and response into existing VisionResponse after checking its exact fields. No notes/OCR text unless approved. Use existing provider limits and bounded HTTP/activity timeouts. Never use external fallback for image content; route must use approved local/self-hosted deployment. Do not put base64 in logs/checkpoints.

## 5. File-by-File Change Plan

Paths below were verified unless marked proposed. Compose files may be generated; identify canonical source before editing.

| File path | Action | Proposed changes | Reason | Risk |
|---|---|---|---|---|
| cml-memoryhive-backend/app/services/processing.py | Modify | EXIF correction, bounded preprocessing, optional vision, independent stage results. | Screenshot extraction. | CPU/memory and partial failure. |
| cml-memoryhive-backend/app/ai/providers/ollama.py | Modify | Add VISION capability and /api/generate image call/schema validation. | Ollama currently text-only. | Model response compatibility. |
| cml-memoryhive-backend/app/ai/factory.py | Modify if needed | Explicit vision model/limits. | Avoid defaulting to text model. | Incorrect model routing. |
| cml-memoryhive-backend/app/ai/policy.py | Modify if needed | Enforce vision local-only and explicit model route. | Privacy boundary. | External egress. |
| cml-memoryhive-backend/app/ai/gateway.py | No change likely | Reuse VisionRequest/Response unless bounds insufficient. | Vision interface exists. | Contract gaps. |
| cml-memoryhive-backend/app/ai/contracts.py | Modify | Add separate description to extraction contract and labeled chunking. | Chunker OCR-only. | Checkpoint compatibility. |
| cml-memoryhive-backend/app/models/models.py | Modify | Nullable visual_description column. | Separate OCR and caption. | Migration. |
| cml-memoryhive-backend/app/schemas/item.py | Modify | Add response field. | Typed API. | Contract update. |
| cml-memoryhive-backend/migrations/versions/020_item_visual_description.py | Create (proposed) | Add nullable Text field and downgrade. | Persist searchable caption. | Rollout/approval. |
| cml-memoryhive-backend/app/api/v1/items.py | Modify | Response, keyword/tsvector search, owner-safe caption snippets. | API and keyword search. | Ranking change. |
| cml-memoryhive-backend/app/ai/hybrid_search.py | Modify | Caption in lexical ranking/snippets. | Shared ranker. | Tuning. |
| cml-memoryhive-backend/app/ai/embedding_pipeline.py | Modify | Labeled caption chunks and backfill. | Semantic index. | Reindex behavior. |
| cml-memoryhive-backend/app/temporal_pipeline/types.py | Modify | Serialize caption checkpoint. | Durable handoff. | Replay compatibility. |
| cml-memoryhive-backend/app/temporal_pipeline/activities.py | Modify | Carry caption to embedding, keep checkpoints bounded. | Temporal extraction/index. | Retry/replay. |
| cml-memoryhive-backend/app/temporal_pipeline/workflows.py | Modify if needed | Revisit extraction timeout/retry. | Existing 10-minute/3-attempt policy. | Completion delay. |
| cml-memoryhive-backend/app/services/analysis.py | Modify | Persist partial results, preserve prior fields, source-guard tags. | Central persistence/auto-apply. | Stale data/tag application. |
| cml-memoryhive-backend/app/services/processing_worker.py | Modify | Match Temporal persistence/index behavior. | Separate worker path. | Path divergence. |
| cml-memoryhive-backend/app/api/v1/suggestions.py | Modify if needed | Expose pending source-aware image tags; accept explicitly. | Existing decision API. | Contract change. |
| cml-memoryhive-backend/app/config.py | Modify | Enable flag/model, pixel/payload limits, optional timeout. | No app pixel cap found. | Config drift. |
| .env.example | Modify | Document settings/local route. | Setup. | Config approval. |
| cml-memoryhive-build/runtime/docker-compose.full.yml | Modify only if canonical | Pass vision settings to API/DB worker. | Full runtime. | Generated file risk. |
| cml-memoryhive-build/runtime/docker-compose.temporal.yml | Modify only if canonical | Pass settings to all workers. | Temporal runtime. | Multiple env blocks. |
| cml-memoryhive-frontend/src/types/api.ts | Modify | Type description/metadata. | API mirror. | Drift. |
| cml-memoryhive-frontend/src/components/ItemDetailPage.tsx | Modify | Separate OCR/caption; show suggestions/status. | Existing detail UI. | UX scope. |
| cml-memoryhive-frontend/src/components/ItemDetailPage.test.tsx | Create if absent | Test distinct fields/partial states. | Exact path not verified. | Check similar tests. |
| cml-memoryhive-backend/tests/test_processing.py | Modify | Orientation, preprocessing, disabled vision, partial failure, retained asset. | Existing OCR tests. | Fixture stability. |
| cml-memoryhive-backend/tests/test_local_automation_providers.py or new test_ollama_vision.py | Modify/Create | Mock request/timeouts/malformed output/local route. | Provider regression. | No live CI calls. |
| cml-memoryhive-backend/tests/test_temporal_stages.py | Modify | Checkpoint, retry, labeled content. | Temporal stages. | Replay fixtures. |
| cml-memoryhive-backend/tests/test_embedding_pipeline.py | Modify | Caption chunks/hash/version/backfill. | Vector pipeline. | Reindex. |
| cml-memoryhive-backend/tests/test_hybrid_search.py | Modify | Caption search, cross-user isolation, stale vectors. | Search contract. | Stub embeddings. |
| cml-memoryhive-backend/tests/test_structured_enrichment.py | Modify | Pending image tags, accept, auto-apply guard/manual tags. | Tag lifecycle. | Test positive threshold. |
| cml-memoryhive-backend/tests/test_item_contract.py | Modify | Additive response field. | API regression. | Serializer drift. |
| cml-memoryhive-backend/pyproject.toml | No change | No dependency needed; Pillow/pytesseract/httpx exist. | Existing dependencies. | None expected. |
| cml-memoryhive-backend/uv.lock | No change | Preserve existing user modification. | User work. | Overwrite risk. |

## 6. Processing Status and Retry Behavior

Reuse existing enums.

| Outcome | processing_status | analysis_status | Result |
|---|---|---|---|
| OCR + vision success | ready | analyzed | Persist all outputs/provenance. |
| Vision disabled, OCR success | ready | analyzed if other stages succeed | Record disabled, never claim vision ran. |
| OCR success, vision fails | ready | degraded | Retain OCR; bounded vision warning. |
| Vision success, OCR fails | ready if usable output persists | degraded | Retain caption and OCR error. Confirm ready means completed asset handling. |
| Both transiently fail | processing during retries; failed at exhaustion | analyzing then failed | Keep upload. |
| Corrupt at upload | no Item; existing 415 | N/A | Reject. |
| Corrupt in worker | failed at retry exhaustion | failed | Keep asset for retry. |
| Manual retry | pending -> processing | pending -> analyzing | Existing retry/version lifecycle. |
| Changed source reanalysis | pending -> ready | new version | Replace stale caption/vector; preserve manual tags/title/notes. |

Represent OCR/vision failures as stage outcomes when the other stage succeeds, not top-level exceptions. If neither yields usable output, terminal failure is truthful. Save OCR checkpoint before vision retry. Do not retry deterministic corrupt/schema failures indefinitely. Verify DB-worker and Temporal retry parity.

## 7. Security and Resource Limits

- Retain max_upload_size_mb and signature/MIME checks.
- Add an explicit decoded-pixel cap; do not rely only on Pillow global bomb thresholds.
- Bound dimensions and resize only an in-memory copy. Apply ImageOps.exif_transpose before OCR/vision; convert to RGB and bounded JPEG/PNG.
- Begin with one deterministic OCR preprocessing pass; no unbounded contrast variants.
- Enforce provider payload size after accounting for base64 expansion.
- Bound output bytes, description length, object/tag counts, term length and confidence; normalize/dedupe.
- Catch decompression bomb, OSError, OCR and model errors at stage boundaries.
- Limit worker vision concurrency. Model artifact size is not total runtime memory; measure target hardware.
- Enforce local/self-hosted route for images, independently of text policies. No external vision fallback.
- Maintain owner filters on Items, chunks, vectors and tags.
- Keep MinIO original on failure/retry; do not log base64, full OCR, caption or prompt.
- Host-native Ollama commonly uses localhost:11434. Docker Desktop commonly uses host.docker.internal:11434; Linux may need host-gateway mapping. Same network uses service DNS.
- Existing Compose passes Ollama settings, but does not define Ollama service. No bundled model or download without approval. Determine canonical Compose generator before changes.

## 8. Testing and Acceptance Criteria

No tests were run for this proposal.

**Mocked tests:**
1. Upload supported images; reject unsupported/mismatched/corrupt/empty/oversized; original hash unchanged.
2. EXIF fixture reaches OCR upright; pixel cap and bounded preprocessing enforced.
3. Mocked Ollama request checks endpoint, explicit model, stream=false, one bounded base64 image and no unrelated user data.
4. Timeout, unavailable, HTTP error, malformed envelope/JSON/schema, oversized output and refusal degrade safely.
5. OCR success + vision failure retains OCR; inverse retains caption; both fail only after bounded retry; disabled accurately labeled.
6. Retry/idempotency, stale job suppression, no duplicate chunks/tags, changed source replaces stale caption/vector.
7. Image suggestions remain pending even when ordinary auto-apply threshold is positive; explicit acceptance applies; manual tags survive; reject/never preferences work.
8. Keyword caption/object search and labeled snippets work.
9. Semantic chunks include labeled OCR/caption, correct version/hash, description-only retrieval works.
10. Two-user caption/tag keyword and semantic search has no cross-tenant result; stale vectors excluded.
11. Vision-disabled regression proves upload/OCR/persistence/search.
12. Frontend shows OCR/caption separately for pending, disabled, degraded, failed and completed.

Existing suites to extend: test_processing.py, test_temporal_stages.py, test_embedding_pipeline.py, test_hybrid_search.py, test_structured_enrichment.py, test_item_contract.py and related frontend component tests.

Optional live-model test is explicitly opted in, only for an already installed local model, never downloads, never runs in normal CI. Not performed here.

**Acceptance:** Upload contract changes only by nullable description; original bytes unchanged; OCR display remains OCR-only; all image/model sizes, timeouts and concurrency bounded; OCR works without vision; model outage plus OCR is degraded not failed; caption keyword/semantic search succeeds when enabled; two-user isolation passes; image tags pending until explicit acceptance; existing manual tags remain; CI model calls mocked.

## 9. Sequence, Risks and Alternatives

1. Verify VisionRequest/Response, route parser and local-only guard. Acceptance: explicit model route works, external image fallback rejected.
2. Add EXIF/OCR resource bounds. Acceptance: deterministic tests, original unchanged.
3. Add Ollama adapter. Acceptance: mocked success/failure, no external route.
4. Add persistence/status and migration for both workers. Acceptance: partial results and retries preserve successful output.
5. Add keyword/semantic indexing and backfill. Acceptance: description-only search and ownership tests.
6. Add pending image suggestions and UI. Acceptance: explicit accept and manual-tag tests.
7. Update canonical runtime source/docs. Acceptance: disabled mode and configured local Ollama both work.

**Risks:** Shared reference is inaccessible; vision contract mapping needs inspection; route can select text-only default; two worker paths may diverge; global auto-apply can apply image tags; migration and reindex needed; model latency/memory/schema unverified; Compose YAML may be generated; uv.lock has user changes.

**Alternatives:** OCR-only first is simplest. JSON metadata avoids migration but complicates dialect-aware search. Appending caption to extracted_text corrupts OCR semantics. Item.summary conflicts with summary meaning. A new analysis table adds unnecessary schema unless metadata/enrichment retention proves insufficient.

## 10. Unresolved Questions and Approval Checklist

Unresolved: shared ChatGPT requirements; objects as typed fields or metadata; source-aware existing suggestions API or separate UI/API; opt-in scope; external or Compose-hosted Ollama; pixel/payload limits; vision-only retry reuse; existing-item backfill; canonical Compose generator; migration/API approval.

- [ ] Approve visual_description column and migration.
- [ ] Approve additive response field and frontend.
- [ ] Confirm captions/objects searchable in keyword and semantic paths.
- [ ] Approve moondream:1.8b and prohibit external fallback.
- [ ] Confirm vision disabled until configured.
- [ ] Approve image tags pending despite global auto-apply threshold.
- [ ] Approve pixel/payload/concurrency caps.
- [ ] Decide if Compose Ollama service or backfill is in scope.
- [ ] Provide/verify shared specification.
- [ ] Explicitly approve final plan before code changes.

## Review Gate

Proposal only. No application source, tests, dependencies, lockfiles, configuration, schema, migrations or frontend files were modified. No package install, model download, migration, commit, push, branch switch, tests or live model call was performed. Implementation has not started and requires explicit subsequent approval.
