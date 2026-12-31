# Architecture

## 1. Goals and scope

| | In scope (v1) | Out of scope (v1) |
|---|---|---|
| Input | TXT, MD, PDF (text layer), DOCX, pasted text | OCR, DICOM, HL7/FHIR feeds |
| Output | Summary, grounded findings, critical flags, draft SOAP note | Diagnosis, treatment recommendations |
| Users | Single clinician, local machine | Multi-tenant, EHR integration |
| Model | Ollama `qwen2.5:7b`, local | Cloud LLMs |

Principles: **local-first privacy**, **every claim grounded**, **deterministic where possible**, **human signs off**.

## 2. Layers

| Layer | Module | Responsibility |
|---|---|---|
| API | `app/api/v1` | HTTP, validation, upload limits, status codes. No business logic. |
| Service | `app/services/report_service.py` | Use-cases: create, process, review, retry. Owns transactions and audit. |
| Workflow | `app/workflow` | LangGraph state machine, including the human-review interrupt. |
| Infrastructure | `app/llm`, `app/db`, `app/rules` | Ollama client, persistence, rules engine, prompt loading. |

Dependencies point inward: the workflow depends on the `LLMClient` **protocol**, not on Ollama, so tests inject a `FakeLLM`.

## 3. Request flow

```mermaid
sequenceDiagram
    actor Dr as Clinician
    participant UI as Streamlit
    participant API as FastAPI
    participant S as ReportService
    participant G as LangGraph
    participant O as Ollama
    participant DB as SQLite

    Dr->>UI: Upload report
    UI->>API: POST /reports
    API->>S: create_from_upload()
    S->>DB: save text + audit(report_uploaded)
    API-->>UI: 202 {report_id}
    API->>S: background: process_report()
    S->>G: ainvoke(state, thread_id)
    G->>O: classify / extract / summarize / draft (JSON schema)
    G->>G: verify grounding, apply rules
    G-->>S: paused at human_review
    S->>DB: results + status=awaiting_review
    UI->>API: GET /reports/{id}/summary (polling)
    Dr->>UI: Approve / edit / regenerate
    UI->>API: POST /reports/{id}/review
    API->>S: apply_review()
    S->>G: ainvoke(Command(resume=decision))
    G-->>S: finalized (or paused again after regeneration)
    S->>DB: final note + audit
```

Processing runs as a FastAPI background task, so HTTP requests never wait for a multi-minute local generation. A queue (Celery/Arq) would only be needed for multi-user throughput.

## 4. Workflow nodes

| Node | Kind | Notes |
|---|---|---|
| `classify_report` | LLM | Falls back to `other` on invalid output (only affects prompt wording). |
| `segment_sections` | Deterministic | Header heuristics. Chooses `single` or `chunked` extraction from a character budget derived from `num_ctx`. |
| `extract_findings` / `_chunked` | LLM | Schema-constrained. Chunked mode maps over sections and de-duplicates. |
| `verify_grounding` | Deterministic | `rapidfuzz.partial_ratio` of evidence quote vs. source. Below threshold goes to `unsupported_findings`. |
| route | Deterministic | Retries extraction (with corrective feedback) if the ungrounded ratio exceeds `max_unsupported_ratio`, up to `max_extraction_attempts`. |
| `flag_critical` | Deterministic | YAML rules: keywords with NegEx-style negation and terminators, plus numeric thresholds. |
| `summarize` | LLM | Uses verified findings only. Returns a deterministic fallback if none. Regeneration raises temperature. |
| `draft_note` | LLM | SOAP fields. Rendered to Markdown with critical results first. |
| `human_review` | `interrupt()` | Resumes with a validated `ReviewDecision`. |
| `finalize` | Deterministic | Edited note or approved draft. |

State (`app/workflow/state.py`) holds JSON-compatible dicts so checkpoints serialize safely. Pydantic validates at node boundaries.

## 5. Error handling

| Failure | Where | Behaviour | HTTP |
|---|---|---|---|
| Ollama not reachable | `OllamaClient` | Retry with exponential backoff and jitter, then `LLMUnavailableError` | report `failed`. `/retry` available |
| Ollama 5xx | `OllamaClient` | Retried as transient | — |
| Model not installed (404) | `OllamaClient` | No retry. Message suggests `ollama pull` | report `failed` |
| Read timeout | `OllamaClient` | **Not retried** (long generation), `LLMTimeoutError` | report `failed` |
| Invalid JSON / schema mismatch | `OllamaClient` | `LLMOutputError`. Classification degrades gracefully | report `failed` |
| Hallucinated evidence | `verify_grounding` | Removed and shown separately. Extraction retried if widespread | — |
| Unsupported/corrupt/empty file | `DocumentParser` | `InvalidDocumentError` | 422 |
| File too large | API | `DocumentTooLargeError` | 413 |
| Review in wrong state | Service | `InvalidStateError` | 409 |
| Unexpected exception | Background boundary | Logged. Sanitized message stored | report `failed` |

All client-facing messages are authored by the app and never include report text, prompts or provider internals.

## 6. Privacy and safety

- Ollama and the app bind to localhost (see `docker-compose.yml`).
- Logs are JSON, carry IDs and metrics only, and pass through a PHI-redaction filter.
- Report text is stored in a local SQLite file, which is git-ignored.
- The UI highlights evidence in the source, shows removed findings, and labels every draft as requiring review.
- Critical-value thresholds are illustrative and must be clinician-owned.

## 7. Trade-offs

| Decision | Alternative | Reason |
|---|---|---|
| LangGraph | Plain function chain | Checkpointing plus `interrupt()` give human-in-the-loop and retry loops without custom state code. |
| JSON schema + verifier | Free-text output | Machine-checkable and traceable. |
| Rules for critical values | LLM judgement | Deterministic, testable, auditable. |
| SQLite | PostgreSQL | No-ops local setup. SQLAlchemy keeps migration easy. |
| Background tasks + polling | Queue | KISS for a single user. |
| Section map-reduce | Vector DB/RAG | A single report rarely needs retrieval. |
| Streamlit | React | Fast to build. API remains UI-agnostic. |
| Regex PHI redaction (logs) | Presidio | No heavy NLP dependency. Swap point documented in `app/core/phi.py`. |
