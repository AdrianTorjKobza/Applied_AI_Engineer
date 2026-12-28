# 💸 Personal Finance AI Coach

**A local-first AI coach that categorizes your bank transactions, flags unusual spending and gives
budgeting advice grounded in your own data. Everything runs on your machine with
[Ollama](https://ollama.com) + Qwen 2.5 7B.**

![Python](https://img.shields.io/badge/python-3.11%2B-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-async-009688)
![LangGraph](https://img.shields.io/badge/LangGraph-agentic-purple) ![Ollama](https://img.shields.io/badge/LLM-qwen2.5%3A7b-black)
![License](https://img.shields.io/badge/license-MIT-green)

> **Code calculates, the LLM explains.** Every number shown by the coach comes from deterministic Python.
> The model's advice must cite metric ids and pass a fact-checker before you see it.

## Features

| | |
|---|---|
| 🧾 **Smart categorization** | Bank-profile CSV import → merchant normalization → rules & learned cache → batched Qwen 2.5 classification with JSON-schema constrained output, repair loop and a confidence-based review queue. Your corrections become rules. |
| 🚨 **Unusual spending** | Five transparent detectors: robust z-score outliers, duplicate charges, large first-time payments, category spikes vs a 3-month baseline, and subscription price changes. The LLM explains each finding on demand. |
| 🤖 **Grounded coaching** | LangGraph workflow for monthly reviews and multi-turn chat. A grounding validator rejects unknown metrics and made-up numbers, the model gets feedback to repair its answer, and a deterministic template is the last resort. |
| 🔒 **Private by design** | No cloud calls. Only normalized merchant names, amounts and dates go into prompts. The synthetic demo data contains no real person or account. |
| 🧪 **Production habits** | Typed Pydantic v2 schemas, DI via FastAPI `Depends`, timeouts + jittered retries, error mapping, 57 tests that run without Ollama, ruff + mypy, CI, Docker. |

## Architecture

```mermaid
flowchart LR
    UI["Streamlit UI"] -->|HTTP| API["FastAPI routers"]
    API --> SVC["Services"]
    SVC --> PURE["Deterministic analytics<br/>detectors · metrics"]
    SVC --> LG["LangGraph<br/>CategorizeGraph · CoachGraph"]
    SVC --> DB[("SQLite")]
    LG --> LLM["LLMProvider"] --> OL["Ollama · qwen2.5:7b"]
    LG --> CP[("Checkpointer<br/>chat threads")]
```

See **[docs/architecture.md](docs/architecture.md)** for the graphs, detector logic, failure-handling matrix and trade-offs.

## Quickstart

**Prerequisites:** Python 3.11+, [Ollama](https://ollama.com/download) (a recent version with structured outputs).

```bash
# 1. Local model
ollama pull qwen2.5:7b

# 2. Install
git clone https://github.com/<your-user>/personal-finance-ai-coach.git
cd personal-finance-ai-coach
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[ui,dev]"
cp .env.example .env

# 3. Run (two terminals)
# FastAPI on http://localhost:8000  (OpenAPI docs at /docs)
make api      # Windows: uvicorn finance_coach.main:app --reload --port 8000

# Streamlit on http://localhost:8501
make ui       # Windows: streamlit run ui/app.py
```

In the UI, click **Load demo data**, or run `make demo`. The first import sends unknown merchants to Qwen
in batches and can take a minute or two, depending on your hardware.

**No Ollama?** Run `make offline` instead of `make api` to explore the UI with a keyword stub and
template advice.

**Docker:** `docker compose up --build` (Ollama stays on the host, reached via `host.docker.internal`).

## Demo walkthrough

The synthetic dataset (`data/demo/`) contains **411 AED transactions from 1 Jul to 27 Dec 2026** for a
Dubai-based demo user, with anomalies planted in December:

| Planted scenario | Detector |
|---|---|
| AED 1,486.50 Carrefour basket (usual ≈ AED 290) | `amount_outlier` |
| Same Amazon order charged twice, a day apart | `duplicate_charge` |
| AED 4,850 at a watch shop never seen before | `new_merchant_high_amount` |
| Netflix AED 49 → AED 63 | `subscription_price_change` |
| Festive-season dining surge | `category_spike` |

1. **Dashboard**: KPIs, budget vs projected spend, 6-month trend, recurring charges.
2. **Transactions → Review queue**: confirm or fix low-confidence categories, which then become rules.
3. **Unusual spending**: alerts with evidence; click **Explain with AI**.
4. **AI Coach**: *Generate monthly review*, then ask e.g. *"How much did I spend at Talabat?"* and expand **Evidence**.

> Tip: set `FC_AS_OF_DATE=2026-12-28` in `.env` to always see December as a month in progress.

## Configuration

All settings use `pydantic-settings` with the `FC_` prefix. See [`.env.example`](.env.example). Key options:
`FC_OLLAMA_MODEL`, `FC_OLLAMA_HOST`, `FC_LLM_REQUEST_TIMEOUT_S`, `FC_CATEGORIZE_CONFIDENCE_THRESHOLD`,
`FC_ANOMALY_ZSCORE_THRESHOLD`, `FC_CATEGORY_SPIKE_RATIO`, `FC_LLM_PROVIDER` (`ollama` | `offline`).

**Your own bank:** add a YAML file to `bank_profiles/` (date format, description column, signed amount
or debit/credit columns) and pick it in **Data & settings**.

## Project structure

```text
src/finance_coach/
├── api/            # routers, dependency wiring, error → HTTP mapping
├── core/           # settings, logging, domain errors
├── domain/         # enums (fixed taxonomy), SQLModel tables, Pydantic schemas, periods
├── repositories/   # DB access
├── services/       # use cases + pure analytics (normalization, detectors, metrics)
├── graphs/         # CategorizeGraph, CoachGraph, grounding validator, template fallback
├── llm/            # LLMProvider protocol, Ollama provider, fake/offline provider, prompt loader
├── prompts/        # versioned Jinja2/Markdown prompts
└── main.py         # app factory + lifespan
ui/                 # Streamlit app (talks to the API only)
scripts/            # synthetic data generator, categorization eval
tests/              # unit, graph, provider-failure and API tests
```

## Quality

```bash
make check   # ruff + mypy + pytest (57 tests, no Ollama required)
make eval    # categorization accuracy / per-category F1 of qwen2.5:7b on the labeled set → docs/eval_results.md
```

The tests cover the provider failure paths (timeout, retry exhaustion, connection refused, 429,
model-not-found without retry, malformed JSON), graph repair loops, grounding rejection, fallbacks,
idempotent re-import and API error mapping.

## Roadmap

- Background import jobs with progress polling
- `Decimal` money type and Alembic migrations
- Tool-calling retrieval for open-ended questions, compared against the current deterministic routing
- OFX/PDF statement parsing, multi-account and multi-currency support
- Few-shot examples from user corrections to personalise categorization

## Disclaimer

Educational project. The coach provides general budgeting guidance based on your data. It is **not**
regulated financial advice.