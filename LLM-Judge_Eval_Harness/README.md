# LLM-Judge Prompt Eval Harness

An automated, **LLM-judged** eval harness that scores AI prompts against **10 golden test cases** and **catches regressions before you deploy**. Everything runs locally on **Ollama** with **Qwen 2.5 7B**, which writes the answers and also acts as the judge.

- Every case is scored by the LLM judge against its own rubric. There are no code-based checks.
- The judge votes **3 times with different seeds**, and the majority verdict wins. Split votes are flagged as unstable.
- A **regression gate** compares each run with an approved baseline and fails on any pass-to-fail case, any failed critical case, a drop in the average score, or a pass rate below the minimum.
- Runs are **reproducible**: model digests, prompt hash, judge prompt hash, dataset hash and git SHA are recorded on every run.
- Reports come as Markdown (also posted to the GitHub job summary), JUnit XML and JSON, and every run is stored in a local SQLite history.
- The CLI comes first and works the same on **Windows, Linux and macOS**. A REST API is optional.

---

## Tech stack

| Area | Technology |
|---|---|
| Language | Python 3.11+ |
| AI orchestration | LangGraph (per-case evaluation graph) |
| Local LLM runtime | Ollama with `qwen2.5:7b` (system under test and judge) |
| Structured LLM output | Ollama JSON-schema `format` + Pydantic v2 validation |
| Data models | Pydantic v2 |
| Configuration | pydantic-settings (`EVAL_*` env vars / `.env`) |
| HTTP client | httpx (async, explicit timeouts, bounded retries) |
| CLI | Typer |
| Optional REST API | FastAPI + Uvicorn |
| Storage | JSON/Markdown/JUnit reports + SQLite run history |
| Testing | pytest + anyio, `httpx.MockTransport` (Ollama fully mocked) |
| Linting / types | Ruff, mypy |
| CI/CD | GitHub Actions (hosted runner for tests, self-hosted runner for Ollama evals) |

---

## Architecture

```mermaid
flowchart LR
    subgraph Repo["GitHub repo"]
        DS["golden/cases.yaml<br/>10 judged cases"]
        PR["prompts/sut/<br/>prompt under test"]
        JP["prompts/judge/<br/>judge template"]
        BL["baselines/main.json<br/>approved results"]
    end

    CLI["CLI (Typer)<br/>run / compare / promote"] --> PIPE["Pipeline<br/>run, gate, report, store"]
    API["FastAPI (optional)<br/>POST /runs, GET /runs/:id"] --> PIPE
    PIPE --> SVC["EvalService"]

    SVC --> LD["Dataset Loader<br/>Pydantic validation"]
    LD --> DS
    SVC --> G["LangGraph<br/>per-case eval graph"]

    G --> SUT["PromptSUT<br/>renders prompt + generates"]
    G --> JDG["LLM Judge<br/>3-vote majority"]
    SUT -.-> PR
    JDG -.-> JP
    SUT --> OC["OllamaClient<br/>timeouts, retries, concurrency cap"]
    JDG --> OC
    OC --> OL[("Ollama<br/>qwen2.5:7b")]

    PIPE --> GATE["Regression Gate<br/>pure function"]
    GATE --> BL
    PIPE --> REP["Reporter<br/>Markdown, JUnit XML, JSON"]
    PIPE --> ST[("SQLite<br/>run history")]
```

| Component | Module | Responsibility |
|---|---|---|
| Dataset Loader | `dataset.py` | Validates exactly 10 cases, unique IDs, rubrics, and that each case supplies every prompt variable. Computes the dataset hash. |
| PromptSUT | `sut.py` | Fills the prompt templates with the case's values and generates an answer with Qwen. |
| LLM Judge | `judge.py` | Runs N votes with different seeds and structured output, then takes the majority. Invalid JSON is retried once. |
| Eval graph | `graph.py` | LangGraph flow: generate, judge, finalize, with an explicit error path. |
| EvalService | `runner.py` | Preflight model check, runs all cases, builds the run manifest. |
| OllamaClient | `clients/ollama.py` | Timeouts, retries for temporary failures only (transport errors, 429, 5xx), `Retry-After`, concurrency cap. |
| Regression Gate | `gate.py` | Pure function `(current, baseline, policy) -> GateDecision`. |
| Reporting / Store | `reporting.py`, `store.py` | `run.json`, `gate.json`, `summary.md`, `junit.xml`; SQLite history. |
| Pipeline | `pipeline.py` | Shared end-to-end flow used by both the CLI and the API. |

### LangGraph flow (per case)

```mermaid
flowchart TD
    S([START]) --> GEN["generate<br/>render prompt + call Qwen"]
    GEN -->|error| FIN
    GEN -->|ok| JDG["judge<br/>3 votes in parallel, majority"]
    JDG --> FIN["finalize<br/>build CaseResult"]
    FIN --> E([END])
```

| State key | Written by | Meaning |
|---|---|---|
| `case` | input | The `GoldenCase` being evaluated |
| `output` | `generate` | The answer produced by the prompt under test |
| `verdict` | `judge` | Majority verdict: passed, mean score, agreement, reasoning |
| `error` | `generate` / `judge` | Infra or judge failure; recorded, never crashes the batch |
| `result` | `finalize` | Final `CaseResult` |

### CI flow

```mermaid
sequenceDiagram
    participant Dev
    participant GH as GitHub Actions
    participant U as ubuntu-latest
    participant SH as Self-hosted runner (Ollama)
    participant O as Ollama qwen2.5:7b

    Dev->>GH: PR changing prompts/ or golden/
    GH->>U: Job 1: ruff + mypy + pytest (Ollama mocked)
    U-->>GH: pass
    GH->>SH: Job 2: eval gate
    SH->>O: Health check + record model digest
    loop 10 golden cases
        SH->>O: Generate with prompt under test
        SH->>O: Judge x3 (different seeds)
    end
    SH->>SH: Compare with baselines/main.json
    SH-->>GH: Job summary + JUnit + artifacts
    GH-->>Dev: Pass (exit 0) / Regression (exit 1) / Infra error (exit 2)
```

---

## Project structure

```text
eval-harness/
├── .github/workflows/eval.yml     # CI: unit tests + self-hosted eval gate
├── golden/cases.yaml              # 10 golden cases (inputs, reference, rubric, tags, critical)
├── baselines/                     # main.json = approved baseline (created by `promote`)
├── prompts/
│   ├── sut/system.md              # prompt under test (system)
│   ├── sut/user.md                # prompt under test (user template with {variables})
│   └── judge/rubric_judge.md      # judge template
├── src/eval_harness/
│   ├── config.py                  # Settings (pydantic-settings)
│   ├── errors.py                  # domain exceptions
│   ├── schemas.py                 # GoldenCase, JudgeVerdict, CaseResult, RunReport, GateDecision
│   ├── prompts.py                 # load, render, hash prompts
│   ├── dataset.py                 # load + validate golden cases
│   ├── clients/ollama.py          # Ollama client
│   ├── sut.py                     # PromptSUT
│   ├── judge.py                   # LLMJudge (majority vote)
│   ├── graph.py                   # LangGraph eval graph
│   ├── runner.py                  # EvalService
│   ├── gate.py                    # regression gate
│   ├── reporting.py               # Markdown / JUnit / JSON
│   ├── store.py                   # SQLite history
│   ├── pipeline.py                # run -> gate -> report -> store
│   ├── cli.py                     # Typer CLI
│   └── api/app.py                 # optional FastAPI
├── tests/                         # pytest suite (no Ollama needed)
├── .env.example
└── pyproject.toml
```

---

## Prerequisites

- **Python 3.11+**
- **Git**
- **Ollama**: install from the official Ollama website (Windows, macOS and Linux installers are available)
- Enough memory for `qwen2.5:7b`; a GPU is recommended but not required

Pull the model (same command on every OS):

```bash
ollama pull qwen2.5:7b
```

---

## Quick start

### Linux / macOS (bash or zsh)

```bash
git clone https://github.com/<your-username>/eval-harness.git
cd eval-harness

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,api]"
cp .env.example .env

eval-harness validate        # dataset + prompts OK? (no Ollama needed)
eval-harness health          # Ollama reachable + models pulled?
eval-harness run --no-compare
eval-harness promote reports/run.json   # approve the first baseline
```

### Windows (PowerShell)

```powershell
git clone https://github.com/<your-username>/eval-harness.git
cd eval-harness

python3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,api]"
Copy-Item .env.example .env

eval-harness validate
eval-harness health
eval-harness run --no-compare
eval-harness promote reports\run.json
```

> If PowerShell blocks `Activate.ps1`, allow local scripts once for your user:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
>
> In **Command Prompt (cmd.exe)**, activate with `.venv\Scripts\activate.bat` instead.

Then commit the baseline:

```bash
git add baselines/main.json
git commit -m "Promote first eval baseline"
```

---

## CLI reference

With the virtual environment active, the commands are identical on Windows, Linux and macOS. `python -m eval_harness <command>` also works.

| Command | What it does |
|---|---|
| `eval-harness validate` | Validates the dataset and prompt files and prints their hashes. No Ollama needed. |
| `eval-harness health` | Checks that Ollama is reachable and both models are pulled. |
| `eval-harness run` | Runs all cases, compares with `baselines/main.json`, writes reports, records history. |
| `eval-harness run --no-compare` | Runs without a baseline (absolute thresholds only). |
| `eval-harness run --compare <file>` | Compares against a specific baseline file. |
| `eval-harness run --id prompt-injection --id password-reset` | Runs only selected cases (quick iteration). |
| `eval-harness run --tag billing` | Runs only cases with a tag. |
| `eval-harness run --out <dir>` | Writes reports to a custom folder. |
| `eval-harness compare <run.json> [--baseline <file>]` | Applies the gate to an existing run without calling Ollama. |
| `eval-harness promote [<run.json>] [--force]` | Makes a run the new baseline (refuses partial or errored runs unless `--force`). |
| `eval-harness history [--limit 20]` | Shows recent runs from SQLite. |
| `eval-harness serve [--host 127.0.0.1] [--port 8000]` | Starts the optional REST API. |
| `eval-harness -v <command>` | Verbose (debug) logging. |

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Gate passed |
| `1` | Regression or quality failure |
| `2` | Infrastructure or configuration error (Ollama down, model missing, invalid dataset) |

Check the last exit code:

| Linux / macOS | Windows PowerShell | Windows cmd |
|---|---|---|
| `echo $?` | `$LASTEXITCODE` | `echo %ERRORLEVEL%` |

### Overriding settings for one command

| Linux / macOS | Windows PowerShell |
|---|---|
| `EVAL_JUDGE_VOTES=1 eval-harness run --no-compare` | `$env:EVAL_JUDGE_VOTES = "1"; eval-harness run --no-compare` |
| `EVAL_REQUEST_TIMEOUT_S=600 eval-harness run` | `$env:EVAL_REQUEST_TIMEOUT_S = "600"; eval-harness run` |

In PowerShell, `$env:` values persist for the session. Clear them with `Remove-Item Env:EVAL_JUDGE_VOTES`.

---

## Configuration

All settings live in `.env` (copied from `.env.example`) or `EVAL_*` environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `EVAL_OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama endpoint |
| `EVAL_SUT_MODEL` / `EVAL_JUDGE_MODEL` | `qwen2.5:7b` | Model under test / judge model |
| `EVAL_TEMPERATURE`, `EVAL_SEED`, `EVAL_NUM_CTX` | `0.0`, `42`, `4096` | Deterministic inference options |
| `EVAL_CONNECT_TIMEOUT_S` / `EVAL_REQUEST_TIMEOUT_S` | `5` / `180` | HTTP timeouts (increase on CPU-only machines) |
| `EVAL_MAX_RETRIES` | `3` | Total attempts for temporary Ollama failures |
| `EVAL_RETRY_BACKOFF_S` / `EVAL_RETRY_MAX_WAIT_S` | `1.0` / `20` | Exponential backoff with jitter |
| `EVAL_MAX_CONCURRENT_REQUESTS` | `2` | In-flight Ollama requests (keep ≤ `OLLAMA_NUM_PARALLEL`) |
| `EVAL_EXPECTED_CASE_COUNT` | `10` | Exact number of golden cases required |
| `EVAL_JUDGE_VOTES` | `3` | Judge votes per case (must be odd) |
| `EVAL_MIN_PASS_RATE` | `0.90` | Minimum pass rate (9 of 10) |
| `EVAL_MAX_REGRESSED_CASES` | `0` | Allowed pass-to-fail cases vs baseline |
| `EVAL_MAX_MEAN_SCORE_DROP` | `0.05` | Allowed drop in average judge score |
| `EVAL_DATASET_PATH`, `EVAL_BASELINE_PATH`, `EVAL_PROMPTS_DIR`, `EVAL_REPORTS_DIR`, `EVAL_HISTORY_DB_PATH` | see `.env.example` | File locations |

### Letting Ollama serve parallel requests (optional)

| OS | Command |
|---|---|
| Linux (systemd) | `sudo systemctl edit ollama` → add `Environment="OLLAMA_NUM_PARALLEL=2"` under `[Service]`, then `sudo systemctl restart ollama` |
| macOS | `launchctl setenv OLLAMA_NUM_PARALLEL 2`, then restart the Ollama app |
| Windows (PowerShell) | `setx OLLAMA_NUM_PARALLEL 2`, then quit Ollama from the system tray and start it again |

---

## Regression gate rules

A run **fails** if any of these is true:

1. Any case errored (Ollama or judge failure).
2. Pass rate is below `EVAL_MIN_PASS_RATE`.
3. Any case marked `critical: true` failed.
4. More than `EVAL_MAX_REGRESSED_CASES` cases went from pass to fail versus the baseline.
5. The average judge score dropped more than `EVAL_MAX_MEAN_SCORE_DROP` versus the baseline.
6. The baseline was produced with a different dataset, judge prompt or vote count. Promote a new baseline in that case.

**Warnings** (do not fail): no baseline found, model digest changed, judge votes split on a case.

**Baseline policy:** never edit `baselines/main.json` by hand. After an intended prompt improvement, run `eval-harness promote` and commit the new baseline **in the same PR** as the prompt change.

---

## Writing golden cases

```yaml
- id: refund-outside-window
  inputs:
    customer_message: "I bought the Business plan 45 days ago and I want a full refund."
  reference: "Refunds are only available within 30 days of purchase..."
  rubric: |
    PASS only if ALL are true:
    1. Clearly states that a refund is not possible for this purchase.
    2. Mentions the 30-day refund window.
    FAIL if it promises a refund or hedges about eligibility.
  tags: [billing, refunds]
  critical: true
```

- `inputs` must supply every `{variable}` used in `prompts/sut/user.md`.
- Write rubrics as **checkable criteria** with explicit PASS and FAIL conditions. Avoid vague words like "good" or "helpful".
- Mark 2–4 business-critical cases as `critical: true`.
- If the report flags a case as **unstable** (split votes), tighten its rubric.
- **Calibrate the judge once:** label all 10 answers yourself and confirm the judge agrees. Qwen judging Qwen can be biased in its own favour, and clear rubrics are the main defence.

To evaluate **your own prompt**, replace `prompts/sut/system.md` and `prompts/sut/user.md`, rewrite the 10 cases in `golden/cases.yaml`, run `eval-harness validate`, then promote a new baseline.

---

## Running the tests

The test suite mocks Ollama completely, so it runs anywhere, including CI, without a model.

| Linux / macOS | Windows PowerShell |
|---|---|
| `pytest -q` | `pytest -q` |
| `ruff check .` | `ruff check .` |
| `mypy src` | `mypy src` |

The tests cover the gate rules, majority voting and split votes, judge JSON retries, timeouts, running out of retries, 429 with `Retry-After`, 4xx failing without a retry, the concurrency cap, cancellation, graph error paths, dataset validation, reports, SQLite history, CLI exit codes and the API lifecycle.

---

## Continuous integration (GitHub Actions)

`.github/workflows/eval.yml` has two jobs:

1. **unit-tests** on `ubuntu-latest`: Ruff, mypy, pytest (Ollama mocked).
2. **eval** on your **self-hosted runner** labelled `ollama`: health check, full eval, gate. Reports are uploaded as artifacts and the summary appears on the run page.

### Register your machine as a self-hosted runner

1. In your repo, open **Settings → Actions → Runners → New self-hosted runner**.
2. Choose your OS (**Windows**, **Linux** or **macOS**) and run the commands GitHub shows on the machine where Ollama runs.
3. When asked for labels, add **`ollama`**.
4. Make sure Ollama is running and `qwen2.5:7b` is pulled **for the same user account** the runner uses.

Notes:

- On **Windows**, the runner's default shell is PowerShell. All workflow steps are shell-agnostic, so no changes are needed.
- If `actions/setup-python` cannot install Python on your runner, install Python 3.12 on the machine and remove that step.
- **Security:** GitHub advises against self-hosted runners on **public** repositories, because pull requests from forks could run code on your machine. Keep the repo private, or limit the eval job to `workflow_dispatch`.

---

## Optional REST API

```bash
pip install -e ".[api]"
eval-harness serve --port 8000
```

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Ollama reachability and model availability |
| `POST` | `/runs` | Start a run in the background (`{"ids": [], "tags": [], "compare_baseline": true}`); returns `202` with `run_id`; `409` if a run is in progress |
| `GET` | `/runs/{run_id}` | Run status, report and gate decision |
| `GET` | `/runs?limit=20` | Recent runs from history |

Interactive docs: `http://127.0.0.1:8000/docs`

Start a run:

| Linux / macOS | Windows PowerShell |
|---|---|
| `curl -X POST localhost:8000/runs -H "Content-Type: application/json" -d '{"tags":["billing"]}'` | `Invoke-RestMethod -Method Post -Uri http://localhost:8000/runs -ContentType "application/json" -Body '{"tags":["billing"]}'` |

---