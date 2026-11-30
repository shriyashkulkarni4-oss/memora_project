# Memoryhive (Memora) — Presentation Slides & Speaker Guide

This document contains slide-ready bullet points, speaker notes, and architectural diagrams designed for a high-impact presentation (PPT) on **Memoryhive (Memora)**.

---

## Slide 1: Problem Statement

### Slide Content (Bullet Points)
- **Digital Information Overload & Fragmentation**:
  - Knowledge workers and students consume thousands of articles, PDFs, screenshots, and URLs across disconnected platforms.
  - Important knowledge gets lost in "browser tab graveyards" and unorganized folder trees.
- **Fragile Background Processing Pipelines**:
  - Traditional background queues (Celery, Redis fire-and-forget) fail when LLM APIs time out or workers crash.
  - Partial failures leave "zombie jobs" or re-run entire 50-page document tasks, burning duplicate compute and tokens.
- **The Search Dilemma: Keyword vs. Semantic**:
  - *Pure Keyword Search (BM25)* fails on synonyms, intent, and cross-lingual meaning.
  - *Pure Vector Search (Dense Embeddings)* hallucinates relevance and struggles with exact terms (part numbers, technical jargon, error codes).
- **Runaway AI Costs & Privacy Blindspots**:
  - Most AI apps lack cost visibility, leading to sudden token bill spikes.
  - Lack of granular consent leads to sensitive user documents leaking to external cloud LLM providers.

### Speaker Notes
> "Good morning/afternoon, everyone. Today, we consume more digital information than ever—research papers, documentation, links, and screenshots. Yet, our tools for storing and retrieving this knowledge remain broken. First, our information is scattered across browser tabs and folders with no centralized intelligence. Second, traditional software pipelines for extracting and enriching files are fragile: if an API call to an LLM times out during a large PDF analysis, standard queue systems like Celery crash and discard the progress, wasting money and time. Third, modern AI search suffers from a fundamental dilemma: keyword search misses synonyms, while pure vector embeddings miss exact serial numbers and technical identifiers. Lastly, organizations and individuals face sudden AI bill shocks and privacy risks because they have zero visibility or governance over which tokens are spent and where their data is sent."

---

## Slide 2: Project Objectives

### Slide Content (Bullet Points)
- **Unified Knowledge Memory Bank**:
  - Build an end-to-end multi-format ingestion hub (PDFs, web articles, images/OCR, notes) accessible via Web and Mobile.
- **Fault-Tolerant, Durable Execution**:
  - Eliminate job failures using **Temporal.io** state-machine orchestration with automatic retries, timeouts, and state checkpointing.
- **Explainable Hybrid Semantic Search**:
  - Deliver near-instant retrieval by fusing **pgvector** dense embeddings and **PostgreSQL full-text search (tsvector)** via **Reciprocal Rank Fusion (RRF)**.
- **Enterprise-Grade AI Cost & Privacy Governance**:
  - Provide a live Admin Control Plane with per-user token quotas, model switching (Gemini, OpenAI, Ollama), and local-first privacy consent toggles.
- **True Multi-Platform Experience**:
  - Provide cross-platform accessibility with responsive web (React/Vite) and mobile (React Native/Expo) with offline resilience.

### Speaker Notes
> "To address these systemic problems, our objective was not just to build another bookmark manager or generic wrapper around ChatGPT. Our goal was to engineer a robust, production-ready intelligent memory system called **Memoryhive**. We set five measurable objectives:
> 1. Ingest any content format reliably—documents, links, and screenshots.
> 2. Implement durable execution so no ingestion job is ever lost midway.
> 3. Create a hybrid search engine combining vector embeddings with lexical matching using Reciprocal Rank Fusion.
> 4. Give users and administrators total cost visibility and consent governance over AI providers.
> 5. Ensure seamless accessibility across desktop web and mobile devices."

---

## Slide 3: Our Solution — Memoryhive (Memora)

### Slide Content (Bullet Points)
- **Comprehensive Knowledge Intelligence System**:
  - A secure, privacy-first personal and team memory bank that turns unstructured content into structured, searchable intelligence.
- **Three Foundational Architectural Pillars**:
  1. **Durable Temporal Ingestion Pipeline**:
     - Decomposes processing into 4 checkpointed activities: Extract, Enrich, Embed, Persist.
     - Self-healing against network glitches, LLM rate limits, and server restarts.
  2. **Hybrid RRF Search Engine**:
     - Dense 768-dimensional vector cosine similarity (`pgvector`) + Sparse full-text keyword matching (`tsvector`).
     - Reciprocal Rank Fusion with threshold tuning for explainable, high-precision retrieval.
  3. **Multi-Model AI Governance Control Plane**:
     - Real-time token and USD cost tracking.
     - Dynamic provider hot-swapping (Google Gemini, OpenAI, Ollama local models).
     - Hard budget circuit breakers and local-only processing toggles.
- **Robust Storage Architecture**:
  - PostgreSQL 16 + pgvector for structured data and vectors; MinIO for high-performance S3-compatible binary storage.

### Speaker Notes
> "Our solution is **Memoryhive**, built on three core pillars.
> Pillar 1 is our Durable Temporal Ingestion Engine. Instead of treating file processing as a single fragile script, we split it into four deterministic activities: Extract, Enrich, Embed, and Persist. If an LLM call fails, Temporal automatically retries just that activity without re-running the extraction.
> Pillar 2 is our Explainable Hybrid Search. We don't rely purely on vector search. We run both dense vector similarity and full-text keyword indexing in parallel, fusing them with the mathematical Reciprocal Rank Fusion algorithm. This ensures users find what they mean, even when searching for exact technical phrases.
> Pillar 3 is our AI Cost Governance and Admin Control Plane. Users can monitor every cent and token spent, switch between cloud models like Gemini and private local models like Ollama with zero code changes, and enforce hard budget caps to avoid unexpected bills."

---

## Slide 4: System Architecture & Workflow Diagram

### Slide Content (Architecture Overview)
- **Ingestion & Processing**: User upload -> MinIO -> Temporal Workflow -> Checkpointed Activities -> Database.
- **Search & Retrieval**: Query -> Parallel Vector + Lexical Search -> RRF Scoring -> Ranked Results.

### Mermaid Diagram 1: End-to-End System Architecture

```mermaid
flowchart TD
    subgraph Clients["Clients"]
        Web["React / Vite Web App"]
        Mobile["React Native / Expo Mobile"]
    end

    subgraph Gateway["API & Storage Layer"]
        API["FastAPI Gateway"]
        MinIO[("MinIO S3 Object Storage")]
        DB[("PostgreSQL + pgvector")]
        Redis[("Redis Cache")]
    end

    subgraph TemporalEngine["Durable Workflow Engine"]
        TScheduler["Temporal Scheduler"]
        TServer["Temporal Server (Port 7233)"]
        TWorker["Temporal Worker Runtime"]
        TUI["Temporal UI (Port 8088)"]
    end

    subgraph AIProviders["AI Runtime Providers"]
        Gemini["Google Gemini API"]
        OpenAI["OpenAI Compatible API"]
        Ollama["Local Ollama Engine"]
    end

    Web -->|REST / Auth| API
    Mobile -->|REST / Sync| API
    API -->|Raw Files| MinIO
    API -->|Metadata & Vectors| DB
    API -->|Session & Cache| Redis

    DB -.->|Poll Pending Jobs| TScheduler
    TScheduler -->|Trigger Workflow| TServer
    TServer -->|Orchestrate Steps| TWorker
    TServer -.->|Status Dashboard| TUI

    TWorker -->|Fetch Raw Binary| MinIO
    TWorker -->|AI Summarization & OCR| AIProviders
    TWorker -->|Write Embeddings & State| DB
```

### Mermaid Diagram 2: AnalyzeItemWorkflow Pipeline

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant API as FastAPI Backend
    participant MinIO as MinIO S3
    participant Temporal as Temporal Engine
    participant Worker as Temporal Worker
    participant AI as AI Model (Gemini/Ollama)
    participant DB as PostgreSQL (pgvector)

    User->>API: Upload File / Submit URL
    API->>MinIO: Store Raw File / HTML
    API->>DB: Insert Item (Status: PENDING)
    API-->>User: Return 201 Created (Instant Response)

    Temporal->>Worker: Execute AnalyzeItemWorkflow
    Worker->>Worker: Activity 1: Extract (Text/OCR)
    Worker->>AI: Activity 2: Enrich (Summary, Topics, Tags)
    AI-->>Worker: Structured Analysis JSON
    Worker->>AI: Activity 3: Embed (768d dense vectors)
    AI-->>Worker: Vector Embeddings
    Worker->>DB: Activity 4: Persist (Atomic DB Commit)
    DB-->>Temporal: Workflow Complete (Status: COMPLETED)
```

### Speaker Notes
> "Looking at our system architecture on this slide: when a user uploads a document via the Web or Mobile app, the API immediately saves the raw file to MinIO object storage, writes a pending record to PostgreSQL, and returns an instant response. In the background, our Temporal Scheduler hands the job to the Temporal Server.
> The worker executes the four activities sequentially:
> First, Activity 1 extracts clean text or performs OCR.
> Second, Activity 2 calls the configured AI model—such as Google Gemini—to extract summaries, tags, and entities.
> Third, Activity 3 chunks the text and computes dense 768-dimensional embeddings.
> Finally, Activity 4 atomically commits the metadata and vector embeddings into PostgreSQL with pgvector.
> If any network glitch occurs during Step 2 or 3, Temporal handles exponential backoff retries without re-extracting the file, guaranteeing 100% data integrity."

---

## Slide 5: Future Scope & Roadmap

### Slide Content (Bullet Points)
- **Graph RAG & Knowledge Graphs**:
  - Connect disparate memories into an interconnected concept graph (Neo4j / Graphiti) for multi-hop semantic reasoning.
- **On-Device Small Language Models (SLMs)**:
  - Deploy quantized models (e.g., Gemma-2B, Llama-3-1B) directly on mobile devices via ONNX / MediaPipe for zero-latency, 100% offline private analysis.
- **Multimodal Video & Audio Memory**:
  - Ingest recorded meetings, lectures, and YouTube videos with automated speaker diarization, Whisper transcription, and visual frame OCR.
- **Collaborative Multi-Tenancy & Team Workspaces**:
  - Role-Based Access Control (RBAC), team memory pools, and granular ACLs for enterprise deployments.
- **Autonomous Memory Synthesizer (Agentic Memory)**:
  - Proactive weekly briefing agents that detect patterns, connect historical notes to current tasks, and draft research dossiers automatically.

### Speaker Notes
> "Looking forward, Memoryhive is designed to evolve into an autonomous intelligence system.
> First, we plan to implement Graph RAG: connecting individual memories into dynamic knowledge graphs so users can perform multi-hop queries like 'What solutions did we propose for the database bottleneck last quarter, and who worked on them?'.
> Second, we are targeting on-device SLMs—running 1B to 2B parameter models directly on mobile devices to provide completely private, offline summarization without contacting the cloud.
> Third, we are expanding multimodal ingestion to support meeting audio and video recordings with speaker diarization.
> Finally, we envision an autonomous memory synthesizer: an AI agent that proactively surfaces connections between past notes and ongoing projects, transforming Memoryhive from a passive archive into an active cognitive partner. Thank you, and we welcome any questions!"
