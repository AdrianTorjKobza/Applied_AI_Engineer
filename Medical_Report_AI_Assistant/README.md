# 🩺 Medical Report AI Assistant

**Summarize clinical reports, highlight key findings, and draft documentation, all running locally.**

A local-first AI assistant POC built with **FastAPI**, **LangGraph** and **Ollama (Qwen 2.5 7B)**. It turns radiology, lab, discharge and pathology reports into a verified summary, flags critical results, and drafts a SOAP-style note for a clinician to review and approve.

---

## Features

| | |
|---|---|
| 🔒 **Local-first** | Inference runs on your machine via Ollama. No report text leaves it. |
| 🧾 **Structured extraction** | Findings are returned as schema-constrained JSON (Ollama `format` + Pydantic). |
| ✅ **Grounding verifier** | Every finding must cite a verbatim quote from the source. Ungrounded findings are removed deterministically, and extraction retries with feedback if too many fail. |
| 🚨 **Rule-based critical flags** | Keyword rules with negation handling ("no pneumothorax" is not flagged) plus numeric lab thresholds, all in a YAML file. No LLM involved. |
| 📝 **Draft clinical note** | SOAP-style draft with critical results on top. |
| 👩‍⚕️ **Human-in-the-loop** | LangGraph `interrupt()` pauses for clinician approval, editing or regeneration. State is checkpointed in SQLite. |
| 📚 **Long reports** | Automatic section-based map-reduce when a report exceeds the context budget. |
| 🧪 **Tested and evaluated** | 80+ offline tests (no LLM needed) plus a golden-set evaluation harness for the real model. |
| 📋 **Audit trail** | Who uploaded, reviewed, edited or approved, and when. |

## 🏗️ Architecture

```mermaid
flowchart LR
    U[Clinician] --> UI[Streamlit UI]
    UI -->|REST| API[FastAPI]
    subgraph Backend
        API --> SVC[ReportService]
        SVC --> PARSE[DocumentParser<br/>TXT · PDF · DOCX]
        SVC --> WF[LangGraph workflow]
        WF --> LLM[OllamaClient<br/>retries · timeouts]
        WF --> RULES[Critical value rules<br/>YAML]
        WF --> VER[Grounding verifier<br/>rapidfuzz]
        SVC --> DB[(SQLite<br/>reports · audit)]
        WF --> CK[(SQLite<br/>LangGraph checkpoints)]
    end
    LLM -->|HTTP| OLL[Ollama · qwen2.5:7b]
    PROMPTS[/prompts/*.md/] --> WF
```

### LangGraph workflow

```mermaid
flowchart TD
    S([START]) --> C[classify_report]
    C --> SEG[segment_sections]
    SEG -->|fits context| E[extract_findings]
    SEG -->|too long| EC[extract_findings_chunked<br/>map per section + dedupe]
    E --> V[verify_grounding]
    EC --> V
    V -->|too many ungrounded & retries left| E
    V -->|too many ungrounded & retries left, chunked| EC
    V -->|ok| F[flag_critical<br/>deterministic]
    F --> SUM[summarize<br/>verified findings only]
    SUM --> N[draft_note]
    N --> R[[human_review<br/>interrupt]]
    R -->|approved / edited| FIN[finalize] --> END([END])
    R -->|regenerate| SUM
```

See [`docs/architecture.md`](docs/architecture.md) for the full design, sequence diagram, error handling and trade-offs.

## 🚀 Quickstart

### Option A: Docker Compose (everything included)

```bash
docker compose up --build
```
On first start this pulls `qwen2.5:7b` (roughly 5 GB). Then open:
- UI: http://localhost:8501
- API docs: http://localhost:8000/docs

> **GPU:** uncomment the `deploy` block in `docker-compose.yml` (NVIDIA). On macOS, run Ollama natively for Apple-silicon acceleration and use Option B.

### Option B: Local Python + native Ollama

Requirements: Python 3.12+ and [Ollama](https://ollama.com).

```bash
ollama pull qwen2.5:7b               # one-time model download
python -m venv .venv && source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
make install                         # Windows: python -m pip install -e ".[ui,dev]"
cp .env.example .env                 # optional

make api                             # terminal 1 → http://localhost:8000/docs
make ui                              # terminal 2 → http://localhost:8501

# Windows Terminal 1 for http://localhost:8000/docs
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --port 8000

# Windows Terminal 2 for http://localhost:8501
.\.venv\Scripts\Activate.ps1
python -m streamlit run ui/streamlit_app.py

```

Try it with the synthetic reports in [`data/samples/`](data/samples).

## 🔌 API

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/reports` | Upload a file (TXT, MD, PDF with text layer, DOCX) → `202` + `report_id` |
| `POST` | `/api/v1/reports/text` | Submit pasted text → `202` + `report_id` |
| `GET` | `/api/v1/reports/{id}` | Status: `processing` · `awaiting_review` · `finalized` · `failed` |
| `GET` | `/api/v1/reports/{id}/summary` | Summary, findings and evidence, critical flags, draft/final note |
| `POST` | `/api/v1/reports/{id}/review` | `approved` / `edited` (200) or `regenerate` (202) |
| `POST` | `/api/v1/reports/{id}/retry` | Re-run a failed report (e.g. Ollama was down) |
| `GET` | `/api/v1/reports/{id}/audit` | Audit trail |
| `GET` | `/api/v1/health` | API, Ollama reachability and model availability |

```bash
# Upload
curl -F "file=@data/samples/lab_panel_hyperkalemia.txt" http://localhost:8000/api/v1/reports
# Poll, then read results
curl http://localhost:8000/api/v1/reports/<id>/summary
# Approve
curl -X POST http://localhost:8000/api/v1/reports/<id>/review \
     -H "Content-Type: application/json" -d '{"decision": "approved", "reviewer": "Dr. Smith"}'
```

Errors use one envelope: `{"error": {"code": "llm_unavailable", "message": "..."}}`.

## ⚙️ Configuration

All settings are environment variables with the `MRA_` prefix (see [`.env.example`](.env.example) and [`app/core/config.py`](app/core/config.py)).

| Variable | Default | Purpose |
|---|---|---|
| `MRA_OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama endpoint |
| `MRA_OLLAMA_MODEL` | `qwen2.5:7b` | Model tag |
| `MRA_OLLAMA_NUM_CTX` | `8192` | Context window. Set explicitly to avoid silent truncation |
| `MRA_LLM_TEMPERATURE` | `0.1` | Low temperature for faithful extraction |
| `MRA_LLM_REQUEST_TIMEOUT_S` | `300` | Per-call timeout for long local generations |
| `MRA_GROUNDING_THRESHOLD` | `85` | Minimum fuzzy-match score (0–100) for evidence |
| `MRA_MAX_UNSUPPORTED_RATIO` | `0.3` | Retry extraction above this share of ungrounded findings |
| `MRA_MAX_UPLOAD_MB` | `10` | Upload size limit |

Critical-value rules live in [`app/rules/critical_values.yaml`](app/rules/critical_values.yaml). **The thresholds are illustrative examples only** and must be defined by clinicians for real use.

## 🧪 Testing and evaluation

```bash
make check     # ruff + mypy (strict) + pytest. No LLM needed; runs in CI
make eval      # golden-set evaluation against your local Ollama model
```

- **Unit/integration tests** use a scriptable `FakeLLM` and cover grounding, negation rules, parsing, prompt rendering, the LangGraph flow (retry, chunking, regenerate, edit), API error mapping, and Ollama client failure modes (timeouts, retries, 404/5xx, invalid JSON, cancellation).
- **Golden-set eval** (`evals/`) reports type accuracy, finding recall, grounding rate, critical-flag recall, false criticals and latency per case. Results are saved to `evals/results/`.

## 📁 Project structure

```text
app/
├── api/v1/          # FastAPI routers (HTTP only) + dependency providers
├── core/            # settings, errors → HTTP mapping, JSON logging, PHI redaction
├── db/              # SQLAlchemy models, session, repository
├── llm/             # LLMClient protocol, Ollama client, prompt loader
├── rules/           # critical-value engine + YAML rules
├── schemas/         # Pydantic models (LLM contracts + API)
├── services/        # ReportService (use-cases), document parsing
├── workflow/        # LangGraph state, nodes, graph, sections, grounding
└── main.py          # app factory + lifespan wiring
prompts/             # versioned prompt templates (.md)
ui/                  # Streamlit app
evals/               # golden set + evaluation runner
data/samples/        # synthetic reports
tests/               # unit + integration tests
docs/                # architecture
```

## 🧭 Design highlights

- **Trust, but verify.** The LLM extracts; deterministic code verifies (grounding) and decides what is critical (rules).
- **Never summarize from nothing.** If no finding is verified, the summary is a fixed "manual review required" message rather than model output.
- **Small model, small tasks.** Each LLM call has one job and one schema, which suits a 7B model.
- **Bounded and observable.** Explicit timeouts, retries only for transient failures, a concurrency semaphore for the single local GPU, and structured logs with no PHI.

## 🗺️ Roadmap

- OCR for scanned PDFs (Tesseract)
- FHIR `DiagnosticReport` export
- Trend comparison across multiple reports for one patient
- Presidio-based de-identification
- Authentication (Keycloak/OIDC) and multi-user roles
