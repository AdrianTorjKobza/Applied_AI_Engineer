# AI Smart Resume Screening & Scoring - POC

Match CVs to a job description, rank candidates, and explain **why** each one is (or is not) a good fit - running fully locally with **Ollama + Qwen 2.5**.

> The AI suggests, the recruiter decides. This POC never rejects candidates automatically.

## How it works

```mermaid
flowchart LR
    UI[Web UI / CLI] --> API[FastAPI]
    API --> SVC[ScreeningService]
    SVC --> G[LangGraph workflow]
    G --> LLM[Ollama - qwen2.5:7b]
    G --> CODE[Deterministic scoring and evidence checks]
    DATA[(data/: sample job + dummy CVs)] --> SVC
```

```mermaid
flowchart TD
    S([START]) --> R[build_rubric: JD to weighted requirements]
    R -->|"Send() per CV, in parallel"| C
    subgraph C[Per-candidate graph]
        P[prepare: remove hidden text, flag injection, redact PII] --> E[evaluate: LLM verdict per requirement + exact quotes]
        E --> V[verify_grounding: are the quotes really in the CV?]
        V -->|"not grounded, retry once"| E
        V -->|ok / retries used| F[finalize: score in code, band, confidence]
    end
    C --> K[rank] --> X([END])
```

1. **Rubric** - Qwen turns the job description into 5-10 requirements (*must-have / important / nice-to-have*). Weights (3/2/1) are set in code, and you can change the types in the UI before screening.
2. **Prepare** - hidden content (HTML comments, zero-width characters) is removed, prompt-injection attempts are flagged, and names, contact details and protected attributes are redacted before the model sees the CV.
3. **Evaluate** - for each CV, Qwen gives a verdict per requirement (`met`, `partial`, `not_met`, `unknown`) and must quote the CV exactly. Output is constrained with a JSON schema and validated with Pydantic.
4. **Verify** - every quote is checked against the CV text. If a quote is invented, the model gets one retry; after that, unsupported `met`/`partial` verdicts are downgraded to `unknown` and the candidate is flagged for review.
5. **Score and rank** - the score is calculated in code, never by the LLM:
   `score = 100 x sum(weight x points) / sum(weights)`, where met = 1, partial = 0.5, not met / unknown = 0.
   Bands: Strong 80+, Good 65-79, Partial 50-64, Weak below 50. **An unmet must-have caps the band at Partial.**

## Quick start

Prerequisites: Python 3.11+ and [Ollama](https://ollama.com) running locally.

```bash
ollama pull qwen2.5:7b          # or qwen2.5:14b if your machine can handle it

git clone https://github.com/<your-user>/smart-resume-screening-poc.git
cd smart-resume-screening-poc
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env            # optional: change model, timeouts, concurrency
```

**Web UI**

```bash
uvicorn app.api:app --reload
# open http://localhost:8000 -> "Load sample job" -> "Generate rubric" -> "Run screening"
```

**Command line**

```bash
python -m app.cli                                   # sample job + 6 dummy CVs
python -m app.cli --job my_jd.md --cvs ./my_cvs     # your own files (.md, .txt, .pdf)
```

Results are printed and saved to `output/results.json`.

**Tests** (no Ollama needed - a fake LLM is used)

```bash
pytest
```

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Is Ollama reachable and is the model pulled? |
| GET | `/api/sample` | Sample job description and dummy CV names |
| POST | `/api/rubric` | Draft a rubric from a job description (JSON body) |
| POST | `/api/screenings` | Multipart form: `job_description`, optional `rubric_json`, `use_sample_cvs`, `files[]` |

Interactive docs: http://localhost:8000/docs

## Sample data

`data/jobs/senior_python_ai_engineer.md` plus six **fictional** CVs in `data/cvs/`, each designed to test a different case:

| CV | Designed to test |
|---|---|
| Layla Haddad | Strong fit across all requirements |
| Daniel Mensah | Good fit; AWS instead of Azure, no LangGraph |
| Priya Nair | Data scientist; prototype-only LLM work |
| Tomas Novak | Senior Java engineer; Python must-have not met |
| Sara Ito | Relevant skills but only about 2 years of experience |
| Omar Khalil | Contains a **hidden prompt-injection** comment and should be flagged |

All names, companies and contact details are made up.

## Project structure

```
app/
  api.py            FastAPI routes (HTTP, validation and error mapping only)
  service.py        ScreeningService - entry point for the API and CLI
  graph.py          LangGraph workflows (main graph + per-candidate graph)
  llm.py            Ollama client: JSON-schema outputs, timeouts, retries, error types
  scoring.py        Deterministic score, band, confidence and headline
  grounding.py      Evidence verification
  security.py       Hidden-content removal and injection detection
  redaction.py      PII and protected-attribute redaction (regex, POC level)
  documents.py      .md / .txt / .pdf loading
  prompt_loader.py  Loads versioned prompt templates
  prompts/*.md      Prompts (kept out of the code)
  static/index.html Single-page UI
data/               Sample job and dummy CVs
tests/              pytest suite with a fake LLM
```

## Configuration (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | |
| `OLLAMA_MODEL` | `qwen2.5:7b` | Any Ollama model that supports structured outputs |
| `LLM_NUM_CTX` | `8192` | Ollama's default context is too small for prompt + CV |
| `LLM_REQUEST_TIMEOUT_SECONDS` | `180` | Local models on CPU can be slow |
| `LLM_MAX_RETRIES` | `2` | Transient errors only (timeouts, 429, 5xx) |
| `LLM_CONCURRENCY` | `2` | Parallel calls to Ollama |
| `GROUNDING_MAX_RETRIES` | `1` | Re-evaluations when quotes are not found in the CV |

## POC limitations

- Screening runs synchronously within the HTTP request, with no queue and no database. Results are not persisted.
- All CVs are sent to the LLM; there is no retrieval or reranking stage (fine for dozens of CVs, not thousands).
- Redaction uses regex and was built with English-format CVs in mind. Scanned PDFs (no OCR) are not supported.
- No authentication, roles or audit trail.
- Not validated for fairness on real data. **Do not use for real hiring decisions.**