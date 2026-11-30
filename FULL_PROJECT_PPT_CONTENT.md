# Memoryhive (Memora) — Complete Full-Stack Project Presentation Guide

This guide provides slide-ready bullet points, technical speaker notes, and workflow diagrams covering the **entire full-stack project** (Web, Mobile, Backend API, Temporal Pipeline, AI Governance, Hybrid Search, and Infrastructure).

---

## Slide 1: Problem Statement (The Full-Stack Knowledge Challenge)

### Slide Content (Bullet Points)
- **Omnichannel Information Fragmentation**:
  - Knowledge workers and students capture information across disparate devices: mobile screenshots, mobile camera photos, browser tabs, PDF research papers, and quick notes.
  - No unified system seamlessly bridges mobile capture with desktop deep-reading.
- **The Mobile vs. Cloud Disconnect**:
  - Most modern web apps fail completely when offline or on unstable networks.
  - Traditional mobile note apps either lack AI intelligence or force sensitive data to sync to third-party clouds without user consent.
- **Fragile Background AI Processing**:
  - Multi-stage document analysis (OCR ➔ Text Chunking ➔ LLM Summarization ➔ Vector Embedding) is computationally expensive.
  - Standard queue architectures (Celery, in-memory threads) crash on network drops or LLM timeouts, causing zombie jobs, lost progress, and duplicate token expenses.
- **Search Retrieval Inadequacies**:
  - *Pure Keyword Search (BM25)* misses semantic intent, synonyms, and multi-lingual queries.
  * *Pure Vector Search* suffers from semantic hallucination and fails on exact technical terms (error codes, part numbers, code snippets).
- **Runaway AI Costs & Privacy Blindspots**:
  - Cloud LLMs introduce unexpected token costs and vendor lock-in.
  - Lack of granular consent policies risks exposing proprietary or private documents to public cloud APIs.

### Speaker Notes
> "Good morning/afternoon everyone. Today, knowledge workers and students are drowning in fragmented information. We save PDFs on our laptops, capture screenshots on our phones, and leave dozens of browser tabs open. Existing solutions fail in three major ways. First, there is a disconnect between desktop and mobile: web apps break when offline, while mobile apps lack deep AI capabilities. Second, background processing pipelines are fragile: if an external LLM times out during a 20-page document extraction, traditional queues crash and discard progress, burning tokens and time. Third, modern search is broken—keyword search misses synonyms, while vector search misses exact technical keywords and error codes. Finally, without strict AI cost and privacy governance, organizations risk massive cloud bills and data privacy breaches. Memoryhive was engineered to solve this entire spectrum."

---

## Slide 2: Project Objectives (The Full Project Scope)

### Slide Content (Bullet Points)
1. **Universal Omnichannel Ingestion**:
   - Ingest PDFs, web links (sanitized HTML + metadata), screenshots/images (OCR), and text notes across Web and Mobile.
2. **Offline-First Mobile Architecture**:
   - Build a native mobile client with local SQLite storage, background sync, and offline resilience using React Native & Expo Router.
3. **Durable, Zero-Loss Pipeline Orchestration**:
   - Implement **Temporal.io** state-machine workflows to guarantee that complex, multi-stage AI analyses survive network drops, rate limits, and server restarts.
4. **Explainable Hybrid Semantic Search**:
   - Merge dense vector cosine similarity (**pgvector**) with sparse full-text search (**tsvector**) using **Reciprocal Rank Fusion (RRF)** for state-of-the-art precision.
5. **AI Cost Governance & Multi-Model Control Plane**:
   - Provide an Admin Control Plane with per-user token quotas, hard budget circuit breakers, dynamic model hot-swapping (Gemini, OpenAI, Ollama), and local-first consent toggles.
6. **Enterprise-Grade Security & DevOps**:
   - Implement JWT authentication, RBAC, GDPR-compliant account lifecycle management (export/anonymize/delete), and a production-grade 12-container Docker Compose microservices stack.

### Speaker Notes
> "Our objective was to build a comprehensive, production-grade knowledge intelligence system called **Memoryhive**. We set six foundational objectives:
> 1. Ingest any content format from any device.
> 2. Implement a true offline-first mobile architecture with SQLite and intelligent synchronization.
> 3. Guarantee zero data loss during AI processing by using Temporal durable workflows.
> 4. Deliver explainable, high-precision retrieval through Reciprocal Rank Fusion combining lexical and vector search.
> 5. Build an enterprise AI governance plane with live token tracking, budget limits, and model switching.
> 6. Package the entire platform into a clean, containerized microservices architecture with strict security and privacy standards."

---

## Slide 3: Our Solution — Memoryhive Full-Stack Architecture

### Slide Content (Bullet Points)
- **The 5-Layer System Architecture**:
  1. **Client Layer**:
     - *Web*: React 18, Vite, TypeScript, Zustand, Tailwind CSS, Reader Mode.
     - *Mobile*: React Native, Expo SDK 57, Expo Router, SQLite offline store, SecureStore.
  2. **API & Security Gateway**:
     - FastAPI (Python 3.11), SQLAlchemy Asyncio, JWT Auth, RBAC, Redis rate-limiting, Alembic migrations.
  3. **Durable Workflow Engine**:
     - Temporal Server, Temporal Scheduler, and Python Temporal Worker executing 4-stage resilient pipelines.
  4. **Multi-Model AI Runtime**:
     - Google Gemini API, OpenAI-compatible endpoints, and Local Ollama; Tesseract OCR; Multilingual-E5 dense vector embeddings.
  5. **Persistence & Storage Layer**:
     - PostgreSQL 16 with `pgvector` for relational state & vector indexes; MinIO S3-compatible storage for raw documents and images; Redis for caching.

### Speaker Notes
> "Memoryhive is architected across five cohesive layers.
> At the Client Layer, we provide a responsive React/Vite desktop web app alongside an Expo React Native mobile app featuring a local SQLite database that lets users read, create, and organize memories even when completely offline.
> At the Gateway Layer, FastAPI handles authentication, rate limiting, and business logic with asynchronous SQLAlchemy.
> At the Orchestration Layer, Temporal ensures every background AI task executes durably with checkpointed progress.
> At the AI Layer, our modular runtime dynamically interfaces with Google Gemini, OpenAI, or local Ollama instances, handling OCR, entity extraction, summarization, and vector embeddings.
> Finally, our Persistence Layer pairs PostgreSQL and pgvector with MinIO S3 object storage for high-performance, secure file management."

---

## Slide 4: Full System Workflow Diagram

### High-Level System Architecture

```mermaid
flowchart TD
    subgraph Clients["1. Omnichannel Clients"]
        Web["Desktop Web (React / Vite)"]
        Mobile["Mobile App (Expo / React Native / SQLite)"]
    end

    subgraph API["2. Gateway & Core Services"]
        FastAPI["FastAPI Backend Gateway"]
        Auth["JWT Auth & Consent Guard"]
        Redis["Redis (Rate Limit & Sessions)"]
    end

    subgraph Storage["3. Persistence Layer"]
        Postgres[("PostgreSQL 16 + pgvector")]
        MinIO[("MinIO S3 Object Storage")]
    end

    subgraph Temporal["4. Temporal Durable Pipeline"]
        TScheduler["Temporal Scheduler"]
        TServer["Temporal Server (:7233)"]
        TWorker["Temporal Worker Runtime"]
        TUI["Temporal Dashboard (:8088)"]
    end

    subgraph AI["5. Multi-Model AI Runtime"]
        OCR["Tesseract / Vision OCR"]
        LLM["Google Gemini / OpenAI / Ollama"]
        Embed["Multilingual Dense Embeddings"]
    end

    Web <-->|REST API| FastAPI
    Mobile <-->|Sync & REST| FastAPI
    FastAPI --> Auth
    FastAPI --> Redis
    FastAPI -->|Raw Binaries| MinIO
    FastAPI -->|Metadata & Vectors| Postgres

    Postgres -.->|Pending Analysis Queue| TScheduler
    TScheduler -->|Enqueue Workflow| TServer
    TServer -->|Dispatch Activities| TWorker
    TServer -.->|Telemetry| TUI

    TWorker -->|Download Content| MinIO
    TWorker -->|Extract Text/OCR| OCR
    TWorker -->|Structured Summaries| LLM
    TWorker -->|Vector Embeddings| Embed
    TWorker -->|Commit Enriched Data| Postgres
```

### Ingestion & Search Dataflow (Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor User as User (Web/Mobile)
    participant GW as FastAPI Gateway
    participant S3 as MinIO S3 Storage
    participant DB as PostgreSQL (pgvector)
    participant Temp as Temporal Orchestrator
    participant AI as AI Runtime (Gemini/Local)

    %% Ingestion Flow
    rect rgb(240, 248, 255)
    Note over User, AI: Ingestion & Analysis Flow
    User->>GW: Upload Document / Link / Note
    GW->>S3: Upload Raw File / HTML Body
    GW->>DB: Insert Item Record (Status: PENDING)
    GW-->>User: 201 Created (Instant non-blocking UI response)
    Temp->>AI: Activity 1: Extract Text & Run OCR
    Temp->>AI: Activity 2: Enrich (Summary, Topics, Entities)
    Temp->>AI: Activity 3: Embed (768d dense chunks)
    Temp->>DB: Activity 4: Atomic Commit (Vectors & Full-Text tsvector)
    end

    %% Hybrid Search Flow
    rect rgb(255, 250, 240)
    Note over User, DB: Hybrid RRF Search Flow
    User->>GW: Search Query ("database recovery temporal")
    GW->>DB: Query 1: Dense Vector Cosine Similarity (pgvector)
    GW->>DB: Query 2: Sparse Lexical Match (tsvector BM25)
    DB-->>GW: Two Ranked Candidate Lists
    GW->>GW: Compute Reciprocal Rank Fusion (RRF) Score
    GW-->>User: Return Ranked, Explainable Search Results
    end
```

### Speaker Notes
> "This slide illustrates the full lifecycle of data in Memoryhive.
> During Ingestion: A user submits a file, note, or link on Web or Mobile. The API stores the raw binary in MinIO S3, inserts a pending record into PostgreSQL, and immediately returns a success response to the user. Behind the scenes, Temporal schedules the four-phase pipeline:
> Phase 1 extracts clean text and runs OCR on images.
> Phase 2 queries the configured AI provider for structured summaries and tags.
> Phase 3 chunks the text and computes 768-dimensional dense embeddings.
> Phase 4 commits the vectors and metadata atomically to PostgreSQL.
> During Search: When a user performs a search, Memoryhive runs two queries simultaneously: a dense vector cosine similarity search in pgvector and a full-text keyword match in tsvector. It then fuses these candidate rankings using Reciprocal Rank Fusion (RRF), ensuring users get exact keyword precision combined with deep semantic understanding."

---

## Slide 5: Future Scope & Roadmap

### Slide Content (Bullet Points)
- **Knowledge Graph RAG (Graphiti / Neo4j)**:
  - Transform isolated memories into an associative knowledge graph to support multi-hop reasoning (e.g., discovering hidden links between projects, people, and research).
- **On-Device Small Language Models (SLMs)**:
  - Run 1B-2B quantized models (Gemma-2B, Llama-3-1B) directly on mobile devices via MediaPipe/ONNX for instant, 100% offline private processing.
- **Multimodal Video & Audio Capture**:
  - Ingest lecture recordings, voice memos, and meetings with automatic speaker diarization, Whisper speech-to-text, and visual slide extraction.
- **Enterprise Collaborative Workspaces & Connectors**:
  - Introduce Team Workspaces with Role-Based Access Control (RBAC), team memory pools, and connectors for Slack, Notion, and Google Drive.
- **Proactive Agentic Synthesizer**:
  - An autonomous background agent that generates weekly briefing dossiers, flags outdated knowledge, and proactively suggests relevant past research for active work.

### Speaker Notes
> "Looking to the future, Memoryhive is positioned to evolve from a personal library into an autonomous cognitive assistant.
> First, we will implement Graph RAG to build knowledge graphs between memories, enabling multi-hop questions like 'What solutions did our team test for database scaling over the last six months?'.
> Second, we plan to bring Small Language Models directly onto mobile hardware using ONNX and MediaPipe, enabling offline AI summarization without transmitting any data over the internet.
> Third, we will expand ingestion to audio and video files with automated transcription and speaker detection.
> Fourth, we will introduce team workspaces with enterprise connectors for Slack, Google Drive, and Notion.
> Finally, we envision an Agentic Synthesizer that works proactively in the background, linking past insights to current tasks and preparing automated briefing dossiers. Thank you for your time, and we look forward to your questions!"
