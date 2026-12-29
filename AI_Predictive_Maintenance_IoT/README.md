# AI Predictive Maintenance for IoT

Local-first predictive maintenance demonstration built with **FastAPI**, **Streamlit**, **PostgreSQL**, **XGBoost**, **Isolation Forest**, **LangGraph**, and **Ollama Qwen2.5 7B**.

> **Scope:** The AI4I dataset supports classification of failure conditions at an observation. This MVP does **not** establish prediction of future failures or remaining useful life. Simulated readings are not actual industrial telemetry. Do not use this demo for safety-critical decisions.

## Architecture

```mermaid
flowchart LR
    S[Python sensor simulator] --> API[FastAPI]
    API --> ML[XGBoost and Isolation Forest]
    API --> DB[(PostgreSQL)]
    UI[Streamlit] --> API
    API --> LG[LangGraph] --> O[Local Ollama Qwen2.5 7B]
```

## Prerequisites

- Python 3.11 or newer
- Docker Desktop (Windows/macOS) or Docker Engine and Compose (Linux)
- [Ollama](https://ollama.com/) installed locally
- [UCI AI4I 2020 dataset](https://archive.ics.uci.edu/dataset/601/ai4i+2020+predictive+maintenance+dataset)

Run commands from the repository root. Download the dataset CSV to `data/raw/ai4i.csv` and retain its original headers (`Type`, `Air temperature [K]`, `Machine failure`, etc.).

## 1. Create the Python environment and train models

### Linux / macOS (Bash)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m training.train --csv data/raw/ai4i.csv --output models
python -m pytest -q
```

### Windows (PowerShell)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m training.train --csv data/raw/ai4i.csv --output models
python -m pytest -q
```

If activation is blocked, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in the current PowerShell session, then retry activation.

### Windows (Command Prompt)

```bat
py -3.11 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -e ".[dev]"
python -m training.train --csv data/raw/ai4i.csv --output models
python -m pytest -q
```

If the Python launcher does not recognize `py -3.11`, install Python 3.11 or use the appropriate installed Python executable.

## 2. Prepare local Ollama

The following commands work in Bash, PowerShell, and Command Prompt:

```bash
ollama pull qwen2.5:7b
ollama list
```

If Ollama is not already running, start it in a separate terminal:

```bash
ollama serve
```

Do not start a second server if Ollama is already running. Docker connects to Ollama using `http://host.docker.internal:11434`. On Linux, ensure Ollama is reachable from Docker, while restricting access with local firewall rules. Never expose Ollama publicly.

## 3. Run with Docker Compose

The same commands work on Linux/macOS Bash, Windows PowerShell, and Windows Command Prompt. Start Docker Desktop first on Windows/macOS.

```bash
docker compose up --build -d
docker compose --profile simulate up -d simulator
docker compose ps
```

Open:

- Streamlit dashboard: http://localhost:8501
- FastAPI documentation: http://localhost:8000/docs
- Health endpoint: http://localhost:8000/api/v1/health

View logs:

```bash
docker compose logs -f api
docker compose logs -f simulator
```

Stop the application:

```bash
docker compose --profile simulate down
```

## 4. Optional: Run without Docker

Copy `.env.example` to `.env` and set `DATABASE_URL=sqlite:///./maintenance.db` for a lightweight local experiment. PostgreSQL remains the recommended Docker database.

### Linux / macOS (Bash)

```bash
cp .env.example .env
# Edit DATABASE_URL in .env to sqlite:///./maintenance.db
python -m uvicorn backend.app.main:app --reload
```

### Windows (PowerShell)

```powershell
Copy-Item .env.example .env
# Edit DATABASE_URL in .env to sqlite:///./maintenance.db
python -m uvicorn backend.app.main:app --reload
```

### Windows (Command Prompt)

```bat
copy .env.example .env
REM Edit DATABASE_URL in .env to sqlite:///./maintenance.db
python -m uvicorn backend.app.main:app --reload
```

In **two additional terminals**, activate the same virtual environment and run these commands separately:

```bash
python -m streamlit run frontend/app.py
```

```bash
python -m simulator.run
```

Stop the simulator with `Ctrl+C`.

## LangGraph workflow

The AI Maintenance Assistant analyzes an existing prediction on demand. Numeric predictions and alert creation do not depend on Ollama.

```mermaid
flowchart TD
    START([START]) --> FETCH[FastAPI retrieves prediction and sensor reading]
    FETCH --> VALIDATE[LangGraph validate node]
    VALIDATE --> CHECK{Evidence available?}
    CHECK -->|No| FALLBACK[Return safe unavailable response]
    CHECK -->|Yes| ANALYZE[LangGraph analyze node]
    ANALYZE --> OLLAMA[Local Ollama API]
    OLLAMA --> QWEN[Qwen 2.5 7B]
    QWEN --> PARSE[Validate structured JSON with Pydantic]
    PARSE --> RESULT{Valid response?}
    RESULT -->|No or provider error| FALLBACK
    RESULT -->|Yes| STORE[FastAPI stores AI analysis]
    STORE --> DISPLAY[Streamlit displays report]
    FALLBACK --> DISPLAY
    DISPLAY --> END([END])
```

### Workflow implementation details

- `backend/app/ai/graph.py` defines the `State` schema, `validate` and `analyze` nodes, conditional routing, and termination.
- FastAPI loads prediction evidence **before** invoking the graph.
- The `analyze` node calls local Ollama with `qwen2.5:7b` and the version-controlled prompt at `backend/app/ai/prompts/maintenance.md`.
- The LLM response is checked against the `MaintenanceReport` Pydantic schema.
- On missing evidence, timeout, provider error, or invalid structured output, the application returns an unavailable response instead of inventing an explanation.
- Successful reports are saved in the `ai_analyses` table.
- This MVP uses a **stateless LangGraph workflow**. Persistent checkpoints and human-approval interrupts are not yet implemented.
- The LLM does not execute maintenance actions or machine-control commands.

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/health` | Health check |
| POST | `/api/v1/sensors/readings` | Ingest a sensor reading and generate a prediction |
| GET | `/api/v1/machines` | List machines |
| GET | `/api/v1/machines/{id}/history` | View recent readings |
| GET | `/api/v1/predictions` | View recent predictions |
| GET | `/api/v1/alerts` | View alerts |
| PATCH | `/api/v1/alerts/{id}?status=acknowledged` | Update alert status |
| POST | `/api/v1/ai/analyze` | Generate an AI maintenance explanation |

Example AI analysis request body:

```json
{"prediction_id": 1, "question": "Explain this risk and recommend safe inspections."}
```

## Limitations and future improvements

- Risk thresholds are illustrative and not calibrated for industrial operations.
- The AI4I training split evaluates snapshot classification, not future failure forecasting.
- The simulator creates synthetic snapshots, not validated degradation trajectories.
- SHAP explanations are not yet implemented as an API endpoint.
- Add alert deduplication, authentication, database migrations, probability calibration, audit logging, and persistent LangGraph checkpoints before production use.
- For genuine remaining useful life estimation, train a separate model on time-series run-to-failure data such as NASA C-MAPSS.