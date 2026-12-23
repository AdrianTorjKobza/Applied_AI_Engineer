# LLM Gateway

**One OpenAI-compatible API in front of your models.** The gateway routes easy prompts to a
small model and hard prompts to a bigger one, caches repeated requests, falls back when a
model fails, and tracks the cost of every call. It runs fully offline against a local
[Ollama](https://ollama.com) with **Qwen 2.5**.

![CI](https://github.com/<your-user>/llm-gateway/actions/workflows/ci.yml/badge.svg)

| Feature | How |
|---|---|
| **Complexity routing** | Explainable heuristic scorer (default) or an LLM judge (`qwen2.5:0.5b`) with structured JSON output and heuristic fallback |
| **Response cache** | SHA-256 exact-match key, TTL, LRU; in-memory or Redis; only deterministic (`temperature=0`) requests by default |
| **Fallback** | Ordered chain per tier, retries with exponential backoff + jitter, `Retry-After`, per-model circuit breaker |
| **Cost tracking** | Per-request cost from a pricing table, persisted to SQLite; report with **savings vs. "everything on the big model"** |
| **Playground** | Single-page UI at `/playground`: chat tester, request inspector, chaos toggle, usage and health |
| **Drop-in** | Works with the official OpenAI SDK: just change `base_url` |

> **Note on prices:** local models are free. `config/models.yaml` uses **mock "shadow prices"**
> to show what the same traffic would cost on a paid API. They are illustrative, not real quotes.

---

## Architecture

```mermaid
flowchart LR
    C[Client<br/>OpenAI SDK / curl / Playground] -->|POST /v1/chat/completions| API[FastAPI<br/>auth · validation · error mapping]
    API --> PIPE[Gateway pipeline<br/>LangGraph StateGraph]
    PIPE --> CACHE[(Cache<br/>memory LRU / Redis)]
    PIPE --> ROUTER[Complexity router<br/>heuristic / LLM judge]
    PIPE --> FB[Fallback executor<br/>retry · backoff · circuit breaker]
    PIPE --> COST[Cost tracker]
    FB --> O1[Ollama qwen2.5:1.5b]
    FB --> O7[Ollama qwen2.5:7b]
    FB --> MC[mock-premium<br/>mocked paid API]
    FB --> MF[mock-flaky<br/>chaos provider]
    COST --> DB[(SQLite<br/>usage_records)]
    CFG[[Settings + models.yaml]] -.-> ROUTER & FB & COST & CACHE
```

### Request pipeline (LangGraph)

```mermaid
flowchart TD
    START([START]) --> check_cache
    check_cache -->|hit| record_usage
    check_cache -->|miss / bypass| classify
    classify --> select_chain
    select_chain --> call_provider
    call_provider -->|success| store_cache
    call_provider -->|failed & candidates left| call_provider
    call_provider -->|all candidates failed| fail
    call_provider -->|invalid request| record_usage
    store_cache --> record_usage
    fail --> record_usage
    record_usage --> END([END])
```

Graph nodes are thin wrappers. All logic lives in plain, framework-independent services
(`app/services/*`) that are unit-tested on their own. The graph adds about 1 ms, which is
negligible next to LLM latency, and makes the branching (early cache exit, fallback loop)
explicit and easy to extend.

### Fallback sequence

```mermaid
sequenceDiagram
    participant C as Client
    participant G as Gateway
    participant K as Cache
    participant R as Router
    participant O7 as qwen2.5:7b
    participant P as mock-premium
    C->>G: POST /v1/chat/completions (model=auto)
    G->>K: get(key)
    K-->>G: miss
    G->>R: classify(messages)
    R-->>G: hard (keyword:design, keyword:compare)
    G->>O7: chat()
    O7--xG: timeout (retried 2x with backoff)
    G->>P: chat()  [fallback]
    P-->>G: answer + tokens
    G->>K: set(key, answer, ttl)
    G-->>C: 200 + X-Gateway-* headers
```

### Routing tiers and fallback chains (`config/models.yaml`)

| Tier | Chain (first = primary) |
|---|---|
| `easy` | `qwen2.5:1.5b` → `qwen2.5:7b` → `mock-premium` |
| `hard` | `qwen2.5:7b` → `mock-premium` → `qwen2.5:1.5b` |

`model` in the request can be `auto` (router decides), an alias (`fast` = easy, `smart` = hard)
or an explicit model (that model first, then the hard chain as a safety net).

### Error handling

| Situation | Behaviour |
|---|---|
| Timeout, connection error, HTTP 429/5xx | Retry the same model (default 2 retries), then next candidate |
| Model not pulled (404), malformed response | Skip to next candidate immediately |
| Provider rejects the request (400) | Stop the chain, return **400** |
| Model failing repeatedly | Circuit opens: skipped for 30 s, then one half-open probe |
| Every candidate failed | **502** `all_providers_failed` with a sanitized list of attempts |
| Whole pipeline too slow | **504** `gateway_timeout` |
| Cache (Redis) or usage DB failure | Logged; the request still succeeds |

---

## Quickstart

**Prerequisites:** Python 3.12+, [Ollama](https://ollama.com) (macOS, Linux or Windows installer).

### 1. Pull the models (all platforms)

```bash
# 0.5b is only needed for the optional LLM-judge router
ollama pull qwen2.5:1.5b
ollama pull qwen2.5:7b
ollama pull qwen2.5:0.5b
```

### 2. Install and run on macOS / Linux

```bash
python -m venv .venv && source .venv/bin/activate
make install            # pip install -e ".[dev,redis]"
cp .env.example .env    # optional
make run                # http://localhost:8000/playground
```

### 2. Install and run on Windows (PowerShell)

`make` is not available on Windows by default, so use the equivalent commands below.

```powershell
# Create and activate a virtual environment
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install the project with dev and Redis extras
python -m pip install --upgrade pip
pip install -e ".[dev,redis]"

# Optional: create your local settings file
Copy-Item .env.example .env

# Run the gateway, then open http://localhost:8000/playground
uvicorn app.main:app --reload --port 8000
```

> **Tips for Windows**
> - If PowerShell blocks the activation script, run this once:
>   `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`
> - In Command Prompt (cmd), activate with `.venv\Scripts\activate.bat` and use `copy .env.example .env`.
> - If the `py` launcher is not installed, use `python -m venv .venv` instead.

#### `make` targets and their Windows equivalents

| `make` target | Windows (PowerShell) command |
|---|---|
| `make install` | `pip install -e ".[dev,redis]"` |
| `make run` | `uvicorn app.main:app --reload --port 8000` |
| `make fake-ollama` | `uvicorn scripts.fake_ollama:app --port 11434` |
| `make test` | `pytest -q` |
| `make lint` | `ruff check . ; ruff format --check .` |
| `make typecheck` | `mypy app` |
| `make check` | `ruff check . ; ruff format --check . ; mypy app ; pytest -q` |
| `make demo` | `python scripts\demo.py` |
| `make demo-chaos` | `python scripts\demo.py --chaos` |
| `make docker-up` | `docker compose up --build -d` |
| `make docker-down` | `docker compose down` |

### No Ollama or no GPU?

Start the bundled fake Ollama server in a second terminal. It mimics `/api/chat` with canned
answers so you can explore everything.

```bash
make fake-ollama                                   # macOS / Linux
uvicorn scripts.fake_ollama:app --port 11434       # Windows (venv activated)
```

If the real Ollama is already running on port 11434, stop it first or run the fake server on
another port and set `GATEWAY_OLLAMA_BASE_URL` accordingly.

### Docker

Ollama stays on the host, and the gateway runs with Redis in containers. On Windows and macOS
this requires Docker Desktop.

```bash
make docker-up                      # macOS / Linux
docker compose up --build -d        # Windows
```

---

## Usage

### curl (macOS / Linux)

```bash
curl -s http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer dev-key-123" \
  -H "Content-Type: application/json" \
  -d '{"model":"auto","temperature":0,
       "messages":[{"role":"user","content":"Compare REST and gRPC trade-offs"}]}' -i
```

### PowerShell (Windows)

```powershell
$headers = @{ Authorization = "Bearer dev-key-123" }
$body = @{
    model       = "auto"
    temperature = 0
    messages    = @(@{ role = "user"; content = "Compare REST and gRPC trade-offs" })
} | ConvertTo-Json -Depth 5

$response = Invoke-WebRequest -Uri http://localhost:8000/v1/chat/completions `
    -Method Post -Headers $headers -ContentType "application/json" -Body $body
$response.Headers                          # X-Gateway-* headers
($response.Content | ConvertFrom-Json).choices[0].message.content
```

> In Windows PowerShell 5.1, `curl` is an alias for `Invoke-WebRequest`. To use the real curl,
> call `curl.exe` and escape the JSON quotes.

Response headers tell you what happened:

```
X-Gateway-Route: hard; reason=heuristic(0.50): keyword:compare,keyword:trade-offs
X-Gateway-Model: qwen2.5:7b
X-Cache: MISS
X-Fallback-Count: 0
X-Cost-USD: 0.000031500
X-Request-ID: 3f2c…
```

The body is a standard `chat.completion` plus an extra `gateway` object (tier, reason,
attempts, latency, cost), which OpenAI SDKs simply ignore.

Cache control: `X-Cache-Policy: default | bypass | force`.

### OpenAI SDK

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="dev-key-123")
reply = client.chat.completions.create(
    model="auto",
    messages=[{"role": "user", "content": "Prove that sqrt(2) is irrational."}],
    temperature=0,
)
print(reply.model, reply.choices[0].message.content)
```

### Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/chat/completions` | OpenAI-compatible chat (non-streaming) |
| `GET` | `/v1/models` | Aliases, models, tiers and prices |
| `GET` | `/v1/usage?start=&end=&group_by=model\|tier\|api_key\|none` | Cost and usage report with savings |
| `GET` | `/v1/usage/recent?limit=20` | Latest requests |
| `GET` | `/health` | Provider reachability, circuit states, cache size |
| `GET/POST` | `/admin/chaos` | Read or toggle chaos mode |
| `DELETE` | `/admin/cache` | Clear the response cache |
| `GET` | `/playground` | Web UI |
| `GET` | `/docs` | Swagger UI |

### Playground

Open **http://localhost:8000/playground**:

![Playground](docs/playground.png)

- **Chat tester:** prompt, model (`auto`/`fast`/`smart`/explicit), temperature, cache policy and sample prompts
- **Request inspector:** tier, routing reason, model used, cache status, every fallback attempt, latency, cost
- **Chaos toggle:** puts `mock-flaky` first in every chain so you can watch fallback and the circuit breaker
- **Usage summary:** actual and baseline cost, savings, cache hit rate, fallback rate, p50/p95 latency
- **Provider health:** reachability and circuit state per model

### Demo script

```bash
make demo          # mixed easy/hard prompts + repeats (cache hits) + usage report
make demo-chaos    # same, plus requests in chaos mode
```

On Windows: `python scripts\demo.py` and `python scripts\demo.py --chaos`.

---

## Configuration

All settings are environment variables with the `GATEWAY_` prefix (see `.env.example`).

| Variable | Default | Description |
|---|---|---|
| `GATEWAY_API_KEYS` | `dev-key-123` | Comma-separated accepted keys |
| `GATEWAY_OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server |
| `GATEWAY_ROUTER_STRATEGY` | `heuristic` | `heuristic` or `llm_judge` |
| `GATEWAY_ROUTER_THRESHOLD` | `0.4` | Score at or above which a prompt is "hard" |
| `GATEWAY_JUDGE_MODEL` | `qwen2.5:0.5b` | Model used by the LLM judge |
| `GATEWAY_CACHE_BACKEND` | `memory` | `memory` or `redis` |
| `GATEWAY_CACHE_TTL_SECONDS` | `3600` | Cache entry lifetime |
| `GATEWAY_MAX_RETRIES` | `2` | Retries per model for transient errors |
| `GATEWAY_REQUEST_TIMEOUT_SECONDS` | `60` | Per-call timeout to a provider |
| `GATEWAY_CIRCUIT_FAILURE_THRESHOLD` | `5` | Failures before a model's circuit opens |
| `GATEWAY_CIRCUIT_RESET_SECONDS` | `30` | Open-circuit cool-down |
| `GATEWAY_CHAOS_MODE` | `false` | Start with chaos mode on |
| `GATEWAY_DATABASE_URL` | `sqlite+aiosqlite:///./data/gateway.db` | Usage store |

Models, aliases, tier chains and prices live in **`config/models.yaml`**.

To set a variable for the current session only:

```bash
export GATEWAY_ROUTER_STRATEGY=llm_judge        # macOS / Linux
```

```powershell
$env:GATEWAY_ROUTER_STRATEGY = "llm_judge"      # Windows PowerShell
```

---

## Project structure

```text
app/
├── main.py                 # app factory + lifespan
├── runtime.py              # composition root (wires all dependencies)
├── config.py               # pydantic-settings
├── api/                    # routes, deps (auth), middleware (request id), error mapping
├── pipeline/               # LangGraph: state, nodes, graph, service facade
├── services/
│   ├── router/             # heuristic + LLM judge (Strategy pattern)
│   ├── cache/              # keys, memory LRU, Redis
│   ├── circuit_breaker.py
│   ├── fallback.py         # retries, backoff, chain execution
│   └── cost.py             # pricing, usage persistence, reports
├── providers/              # Ollama, mock-premium, mock-flaky, registry
├── prompts/                # versioned prompt templates (complexity_judge.md)
├── db/                     # SQLAlchemy models + session
└── static/playground.html  # the UI (vanilla HTML/JS, no build step)
config/models.yaml          # catalog: aliases, tiers, prices
scripts/                    # demo.py, fake_ollama.py
tests/                      # unit + integration (Ollama mocked with respx)
```

## Development

```bash
make check     # ruff + mypy --strict + pytest (macOS / Linux)
```

```powershell
ruff check . ; ruff format --check . ; mypy app ; pytest -q    # Windows
```

The test suite needs **no running model**: Ollama is mocked with `respx`. It covers routing,
cache rules, TTL/LRU, circuit-breaker transitions, retries and backoff, `Retry-After`,
fallback, 502/400/401/504 mapping, the cost math, the savings report and OpenAI SDK
compatibility.

## Roadmap

- Streaming (SSE) responses
- Semantic cache (embeddings via `nomic-embed-text`)
- Per-key quotas and rate limiting
- Prometheus metrics / OpenTelemetry traces
- Real cloud providers behind the same `LLMProvider` interface