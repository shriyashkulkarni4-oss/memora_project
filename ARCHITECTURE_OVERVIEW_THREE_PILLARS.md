# Memoryhive Architecture: The Three Core Pillars

This document provides a comprehensive technical breakdown of the three foundational pillars of the **Memoryhive (Memora)** platform:
1. **Temporal Durable Workflow Engine**
2. **Explainable Hybrid & Semantic Search (RRF)**
3. **AI Cost Governance, Budgets & Admin Control Plane**

---

## Pillar 1: Temporal Durable Workflow Engine

### 1.1 Why Temporal?
Traditional background task architectures (e.g., Celery, Redis Streams, or fire-and-forget in-process worker threads) suffer from critical failure modes in AI-heavy pipelines:
- **Flaky External APIs**: Network drops, LLM rate limits, and provider timeouts often kill background tasks midway.
- **State Loss & Zombie Jobs**: If a worker process restarts during a 10-page PDF OCR operation, the job is either lost or restarted from scratch, burning duplicate compute and API tokens.
- **Lack of Granular Retries**: An entire job fails even if only the final embedding stage encounters a transient error.

Memoryhive replaces fragile task queues with **Temporal**, an event-driven durable execution engine. Workflows in Temporal are fault-tolerant, deterministic state machines that persist execution state and progress history across process crashes, server restarts, and infrastructure failures.

---

### 1.2 Infrastructure & Pipeline Topology

The Temporal stack runs within the Docker Compose environment across dedicated containers:
- **`cml-memoryhive-temporal-db`**: Dedicated PostgreSQL instance (Port `5432` internal) storing workflow state, events, and queues.
- **`cml-memoryhive-temporal`**: Temporal Server (Port `7233`) orchestrating execution history and task queues.
- **`cml-memoryhive-temporal-ui`**: Web Dashboard ([http://localhost:8088](http://localhost:8088)) visualizing active, running, completed, and failed workflows.
- **`cml-memoryhive-temporal-scheduler`**: Polling daemon that reads `pending` jobs from the primary database and enqueues workflows.
- **`cml-memoryhive-temporal-worker`**: Python runtime running the Temporal SDK to execute registered activities and workflows.

```mermaid
flowchart LR
    A[Client Upload / Link Capture] --> B[FastAPI Backend]
    B --> C[(Primary PostgreSQL)]
    C -.-> D[Temporal Scheduler]
    D --> E[Temporal Server :7233]
    E --> F[Temporal Worker]
    F --> G[Activity 1: Extract]
    F --> H[Activity 2: Enrich]
    F --> I[Activity 3: Embed]
    F --> J[Activity 4: Persist]
    J --> C
    E -. Inspect .-> K[Temporal UI :8088]
```

---

### 1.3 The Core Workflow: `AnalyzeItemWorkflow`

Located in [`app/temporal_pipeline/workflows.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/temporal_pipeline/workflows.py), `AnalyzeItemWorkflow` decomposes item processing into 4 independently retryable, checkpointed activities:

```python
# app/temporal_pipeline/workflows.py
@workflow.defn
class AnalyzeItemWorkflow:
    @workflow.run
    async def run(self, request: AnalysisWorkflowInput) -> AnalysisOutcome:
        # 1. Extraction Activity
        await workflow.execute_activity(
            extract_item_activity, request,
            start_to_close_timeout=timedelta(seconds=180),
            retry_policy=RetryPolicy(maximum_attempts=3)
        )
        # 2. Enrichment Activity (LLM Summary & Metadata)
        await workflow.execute_activity(
            enrich_item_activity, request,
            start_to_close_timeout=timedelta(seconds=120),
            retry_policy=RetryPolicy(maximum_attempts=3)
        )
        # 3. Dense Vector Embedding Activity
        await workflow.execute_activity(
            embed_item_activity, request,
            start_to_close_timeout=timedelta(seconds=120),
            retry_policy=RetryPolicy(maximum_attempts=3)
        )
        # 4. Atomic Persistence Activity
        return await workflow.execute_activity(
            persist_analysis_activity, request,
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(maximum_attempts=5)
        )
```

#### Detailed Breakdown of Activities ([`app/temporal_pipeline/activities.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/temporal_pipeline/activities.py)):

1. **`extract_item_activity`**:
   - **Links**: Sanitized HTML scraping via `ReadableHtmlParser`, extracting title, OpenGraph tags, published date, author, favicon, and clean body text.
   - **Documents (PDFs)**: Streams binary content from MinIO S3 object storage; parses textual pages using `pypdf`.
   - **Screenshots / Images**: Runs OCR engine (Tesseract or Gemini vision) to extract on-image text and detect visual objects.
   - *Checkpoint*: Results saved into `stage_data["extraction"]`.

2. **`enrich_item_activity`**:
   - Dispatches contextual text to the configured AI provider (Google Gemini, Ollama, OpenAI, etc.).
   - Generates strict structured JSON: `summary`, `detailed_summary`, `topics`, `suggested_tags`, `entities`, `key_phrases`, and `content_language`.
   - *Graceful Degradation*: If the external LLM is down or rate-limited, the activity records the degradation and falls back to deterministic extraction rather than halting the pipeline.

3. **`embed_item_activity`**:
   - Chunks normalized document text using a sliding window (default: 2,000 characters with 200-character overlap).
   - Generates 768-dimensional vector embeddings for each chunk via local embedding models (`multilingual-e5-base`) or Gemini embeddings.
   - Registers chunk IDs and vector index IDs in checkpoint data.

4. **`persist_analysis_activity`**:
   - Performs atomic database update: commits extracted text, summary, attribution badge, vector chunks, and auto-generated tags.
   - Updates `Item.analysis_status = "analyzed"` and `Item.processing_status = "ready"`.
   - Emits Prometheus metrics (`ANALYSIS_OUTCOMES`, `ACTIVITY_DURATION`).

---

## Pillar 2: Explainable Hybrid & Semantic Search (RRF Engine)

### 2.1 The Retrieval Problem
Modern search systems face a fundamental tradeoff:
- **Keyword Search (BM25 / SQL ILIKE)**: Excels at exact tokens (URLs, product codes, unique names, acronyms) but fails completely on conceptual or conversational queries (e.g., searching *"how to configure java web server"* misses a document titled *"Apache Tomcat Setup Guide"*).
- **Pure Dense Vector Search**: Captures conceptual relationships and synonyms, but hallucinates relevance on exact keyword filters, handles jargon poorly, and cannot explain why a document matched.

---

### 2.2 Reciprocal Rank Fusion (RRF) Architecture

Memoryhive combines lexical precision and dense semantic vectors using a **Reciprocal Rank Fusion (RRF)** scoring engine in [`app/ai/hybrid_search.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/ai/hybrid_search.py).

```mermaid
flowchart TD
    Q[User Search Query] --> T1[Track A: Lexical Scoring]
    Q --> T2[Track B: Dense Vector Embedding]

    T1 --> L1[Exact Title Match +12]
    T1 --> L2[Tag Match +9]
    T1 --> L3[URL & Domain Match +7]
    T1 --> L4[Full-Text Phrase +3]

    T2 --> V1[Cosine Similarity on 768-dim Vectors]
    V1 --> V2[Semantic Threshold Filtering >= 0.25]

    L1 & L2 & L3 & L4 --> R1[Ranked Lexical List]
    V2 --> R2[Ranked Semantic List]

    R1 & R2 --> RRF[Reciprocal Rank Fusion Algorithm]
    RRF --> OUT["Ranked Match Results + Explainability Badges (exact, tag, semantic)"]
```

---

### 2.3 Mathematical Formulation & Scoring

For any document $d$, its unified score $RRF(d)$ is computed as:

$$RRF\_Score(d) = \sum_{m \in M} \frac{W_m}{k + r_m(d)}$$

Where:
- $M = \{\text{lexical}, \text{semantic}\}$ (the retrieval modalities)
- $r_m(d)$ is the rank order position of document $d$ within modality $m$ (1-indexed)
- $k$ is the smoothing constant (default: `60`), which prevents high ranks from dominating the score
- $W_{\text{keyword}} = 1.25$ (configurable priority for exact keywords)
- $W_{\text{semantic}} = 1.0$ (semantic vector weight)

#### Implementation Snippet ([`app/ai/hybrid_search.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/ai/hybrid_search.py#L88-L121)):

```python
def reciprocal_rank_fusion(
    lexical: list[SearchSignals],
    semantic: list[tuple[str, float, str | None]],
    *,
    rrf_k: int = 60,
    keyword_weight: float = 1.25,
    semantic_weight: float = 1.0,
) -> tuple[RankedSearchMatch, ...]:
    scores: dict[str, float] = {}
    details: dict[str, tuple[list[str], str | None, float | None]] = {}

    # Rank 1: Lexical Candidates
    for rank, signal in enumerate(lexical, start=1):
        scores[signal.item_id] = scores.get(signal.item_id, 0) + keyword_weight / (rrf_k + rank)
        details[signal.item_id] = (list(signal.reasons), signal.snippet, None)

    # Rank 2: Semantic Candidates
    for rank, (item_id, similarity, snippet) in enumerate(semantic, start=1):
        scores[item_id] = scores.get(item_id, 0) + semantic_weight / (rrf_k + rank)
        reasons, existing_snippet, _ = details.setdefault(item_id, ([], None, None))
        reasons.append("semantic")
        details[item_id] = (reasons, existing_snippet or snippet, similarity)

    return tuple(
        RankedSearchMatch(
            item_id=item_id,
            score=score,
            reasons=tuple(dict.fromkeys(details[item_id][0])),
            snippet=details[item_id][1],
            semantic_score=details[item_id][2],
        )
        for item_id, score in sorted(scores.items(), key=lambda x: -x[1])
    )
```

---

### 2.4 Explainable Search UI

In the frontend ([`src/components/ItemCard.tsx`](file:///d:/memoryhive/cml-memoryhive-frontend/src/components/ItemCard.tsx#L101-L105)), every result includes an explainability pill:
```tsx
{item.search_match ? (
  <div className="search-explanation" aria-label="Why this result matched">
    <span>Matched by {item.search_match.reasons.join(', ')}</span>
    {item.search_match.snippet ? <p>{item.search_match.snippet}</p> : null}
  </div>
) : null}
```
Users clearly see whether a result appeared due to an **exact title match**, a **tag match**, or **semantic understanding**, complete with the contextual snippet.

---

## Pillar 3: AI Cost Governance, Budgets & Admin Control Plane

### 3.1 The Production Need
Without strict runtime constraints:
1. Malicious or unintentional high-volume user activity can exhaust monthly LLM API quotas in minutes.
2. Cloud billing surprises can compromise operational viability.
3. Teams cannot easily switch between local (Ollama) and cloud models (Gemini, OpenAI) without code changes or restarts.

---

### 3.2 The Admin Control Interface ([`src/components/AICostBudgetsPanel.tsx`](file:///d:/memoryhive/cml-memoryhive-frontend/src/components/AICostBudgetsPanel.tsx))

Accessed via `http://localhost:3000/admin` under **AI Models & Cost Budgets**:

```
+-----------------------------------------------------------------------------------+
|  [COINS] Today Tokens   |  [COINS] Month Tokens   |  [CPU] Active Provider/Plan   |  [SHIELD] Month Spend |
|      184,200            |      1,420,500          |      Google Gemini            |       $0.1420         |
|  Remaining: 815,800     |  Remaining: 8,579,500   |      gemini-2.5-flash         |    Budget: $50.00     |
+-----------------------------------------------------------------------------------+
|  [SHIELD ALERT] Token Guardrail Active: When tokens/budgets are exhausted,        |
|  items automatically receive a deterministic fallback summary instead of failing. |
+-----------------------------------------------------------------------------------+
```

#### Key Capabilities:
- **Live Observability**: Real-time aggregation of today's tokens, monthly tokens, and exact dollar spend calculated from provider rate tables.
- **Global Financial Caps**:
  - `daily_cost_budget_usd`: Hard daily spending threshold.
  - `monthly_cost_budget_usd`: Hard monthly spending threshold.
  - `daily_token_budget` & `monthly_token_budget`: Maximum token consumption ceilings.
- **Per-User Quotas**:
  - `per_user_daily_token_quota`: Enforces fair usage and prevents single-user script abuse.
  - Granular overrides per individual user account.

---

### 3.3 Dynamic Hot-Swapping Runtime (`AIRuntimeConfig`)

The platform implements dynamic runtime provider reconfiguration in [`app/services/ai_runtime.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/services/ai_runtime.py). Administrators can switch presets without stopping or restarting backend containers:

| Preset | Provider | Deployment Type | Primary Models | Use Case |
| :--- | :--- | :--- | :--- | :--- |
| **Ollama** | `ollama` | Local / Self-Hosted | `gemma2:2b`, `llama3.2:3b`, `qwen2.5:3b` | 100% offline, private, zero cost |
| **Google Gemini** | `gemini` | Cloud API | `gemini-2.5-flash`, `gemini-3.6-flash` | High-speed multimodal OCR & summaries |
| **OpenAI** | `openai_compatible` | Cloud API | `gpt-4o-mini`, `gpt-4o` | Enterprise standard OpenAI ecosystem |
| **OpenRouter** | `openrouter` | Gateway Router | `gemini-2.0-flash`, `claude-3.5-haiku` | Unified multi-model fallback access |

---

### 3.4 The Budget Guardrail Engine ([`app/ai/budgets.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/ai/budgets.py))

Before executing any LLM call, the `DatabaseBudgetGuard` runs a two-phase transaction:
1. **Pre-flight Reservation (`reserve`)**:
   - Calculates estimated tokens: $\text{tokens} = \max(1, \text{len(context)} / 4)$.
   - Verifies whether the request fits within global daily/monthly tokens and cost budgets.
   - Verifies whether the requesting user's daily quota has room.
   - *If exhausted*: Raises `BudgetExceededError`.
2. **Post-call Settlement (`settle`)**:
   - Replaces estimated tokens with actual counts returned by provider `usageMetadata`.
   - Records the run in `AIRunRecorder` audit tables for precise financial accountability.
3. **The Graceful Fallback**:
   - When a budget cap is hit, Memoryhive **does not throw a 500 error** or fail the user upload.
   - The pipeline catches the error and executes `fallback_summary` (deterministic extractive summarization), ensuring uninterrupted user experience.

---

## Architecture Summary Matrix

| Pillar | Core Technologies | Primary File Paths | Key Operational Metric |
| :--- | :--- | :--- | :--- |
| **1. Temporal Workflow** | Temporal Server, Temporal Python SDK, PostgreSQL | [`app/temporal_pipeline/workflows.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/temporal_pipeline/workflows.py)<br>[`app/temporal_pipeline/activities.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/temporal_pipeline/activities.py) | Zero data loss; independent activity retries; stage checkpoints |
| **2. Hybrid RRF Search** | Reciprocal Rank Fusion, Vector Embeddings, Cosine Similarity | [`app/ai/hybrid_search.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/ai/hybrid_search.py)<br>[`app/api/v1/items.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/api/v1/items.py) | $W_{\text{keyword}} = 1.25$, $W_{\text{semantic}} = 1.0$, $k = 60$; explainable search match reasons |
| **3. AI Cost & Budgets** | React, FastAPI, SQLAlchemy, Database Budget Guard | [`src/components/AICostBudgetsPanel.tsx`](file:///d:/memoryhive/cml-memoryhive-frontend/src/components/AICostBudgetsPanel.tsx)<br>[`app/ai/budgets.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/ai/budgets.py)<br>[`app/services/ai_runtime.py`](file:///d:/memoryhive/cml-memoryhive-backend/app/services/ai_runtime.py) | Real-time dollar & token meters; per-user daily quotas; hot-swappable presets |
