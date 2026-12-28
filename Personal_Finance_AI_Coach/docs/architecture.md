# Architecture & design notes

## 1. Guiding principle

**Code calculates, the LLM explains.** Qwen 2.5 7B runs locally and is good at reading merchant names and
writing clear text. It is not reliable at arithmetic. Every number the user sees comes from deterministic
Python, and generated advice must pass a grounding validator before it is shown.

| Capability | Primary engine | LLM role |
|---|---|---|
| Categorization | Rules → learned cache → LLM | Batched classification into a fixed enum (JSON-schema constrained) |
| Unusual spending | 5 statistical detectors | On-demand plain-language explanation + next step |
| Budget advice | `FinancialSnapshot` metrics | Writes advice that must cite metric ids; validated and repaired |

## 2. Components

```mermaid
flowchart LR
    UI["Streamlit UI"] -->|HTTP/JSON| R

    subgraph API["FastAPI backend"]
        R["Routers<br/>HTTP + validation"] --> S["Services<br/>Import · Categorization · Anomaly · Insights · Planning · Coach"]
        S --> REPO["Repositories"]
        S --> G["LangGraph<br/>CategorizeGraph · CoachGraph"]
        S --> PURE["Pure analytics<br/>normalization · detectors · metrics"]
        G --> P["LLMProvider (Protocol)"]
    end

    REPO --> DB[("SQLite<br/>SQLModel + aiosqlite")]
    G --> CP[("LangGraph checkpointer<br/>AsyncSqliteSaver")]
    P --> O["OllamaProvider<br/>qwen2.5:7b"]
    P -. tests / offline .-> F["FakeProvider"]
```

- **Routers** only handle HTTP, validation and error mapping (`api/errors.py`).
- **Services** orchestrate use cases and own transactions (commit boundaries).
- **Pure analytics** (`services/anomaly_detection.py`, `metrics.py`, `recurring.py`, `aggregation.py`)
  take `TxnView` objects and have no I/O, so they are trivial to unit test.
- **Graphs** are DB-agnostic. `CategorizeGraph` receives contexts and rules and returns decisions.
  `CoachGraph` reads data through a `CoachDataSource` protocol passed via LangGraph's runtime context.
- **LLMProvider** is a Protocol (dependency inversion). `OllamaProvider` handles timeouts, retries and
  error mapping. `FakeProvider` scripts any behaviour for tests and powers `FC_LLM_PROVIDER=offline`.

## 3. Import & categorization flow

```mermaid
sequenceDiagram
    participant UI as Streamlit
    participant API as POST /imports
    participant IS as ImportService
    participant CS as CategorizationService
    participant CG as CategorizeGraph
    participant O as Ollama (Qwen 2.5 7B)
    participant AS as AnomalyService
    UI->>API: CSV + bank profile
    API->>IS: import_statement()
    IS->>IS: parse (YAML profile) · normalize merchant · dedup hash
    IS->>CS: categorize_pending()
    CS->>CG: run(merchant contexts, rules)
    CG->>CG: apply rules / learned cache
    loop per batch of unknown merchants
        CG->>O: classify (format = JSON schema, temperature 0)
        O-->>CG: CategorizationBatch
        CG->>CG: validate ids → repair with feedback (≤2) → confidence routing
    end
    CG-->>CS: decisions
    CS->>CS: persist · cache confident answers as rules
    IS->>AS: scan(affected periods)
    API-->>UI: ImportResult (counts, degraded flag)
```

### CategorizeGraph

```mermaid
flowchart TD
    S([START]) --> R[apply_rules]
    R -->|queue empty| E([END])
    R -->|unknown merchants| N[next_batch]
    N --> C[classify]
    C --> V[validate]
    V -->|valid| A[accept<br/>confidence ≥ 0.7 → done<br/>else → review queue]
    V -->|"invalid & attempts ≤ 2"| C
    V -->|LLM unavailable / timeout| D[degrade_remaining<br/>→ review queue]
    A -->|more batches| N
    A -->|done| E
    D --> E
```

**Learning loop:** confident LLM answers are cached as `MerchantRule(source=llm)`. User corrections create
`MerchantRule(source=user)`, which always wins (precedence `user > seed > llm`) and are applied to every
transaction from that merchant. The LLM is called less with every import.

## 4. Anomaly detectors

| Detector | Logic | Noise controls |
|---|---|---|
| `amount_outlier` | Robust z-score `0.6745·(x−median)/MAD` vs the merchant's own history | ≥ 5 past charges, z ≥ 3.5, ≥ 1.5× median, ≥ AED 50 above median |
| `duplicate_charge` | Same merchant + amount within 2 days | ≥ AED 100; skipped if that exact amount is habitual (≥ 3 times in 90 days) |
| `new_merchant_high_amount` | First-ever payment to a merchant ≥ AED 1,000 | Only after 60 days of history exist |
| `category_spike` | Projected month-end vs 3-month average | Ratio ≥ 1.5, +AED 200, ≥ 7 days elapsed, ≥ 2 baseline months; skips `other` |
| `subscription_price_change` | Monthly series (25–35 day gaps, ≥ 3 charges) whose last amount moved ≥ 5% | Previous amounts must be stable (≤ 1%), so variable bills are ignored |

Projection treats fixed costs (housing, utilities, subscriptions, education, fees) as
`max(actual, 3-month average)` instead of linear extrapolation, so rent paid on the 1st is not tripled.

Findings have stable fingerprints. Re-scans update untriaged findings, delete stale ones and keep
confirmed/dismissed ones as history. Explanations are generated **on demand** (button or
`POST /anomalies/explain`) so imports stay fast.

## 5. CoachGraph

```mermaid
flowchart TD
    S([START]) --> LP[load_profile]
    LP --> CS[compute_snapshot]
    CS -->|review| SF[select_focus<br/>over-budget, rising categories, alerts, savings]
    CS -->|chat| RQ[retrieve_for_question<br/>category synonyms + merchant history]
    SF --> G[generate<br/>LLMAdvice / LLMChatAnswer]
    RQ --> G
    G --> V[validate_grounding]
    V -->|grounded| FZ[finalize<br/>attach evidence metrics]
    V -->|"fails & attempts ≤ 2"| G
    V -->|fails / LLM down| FB[fallback<br/>template advice, degraded=true]
    FZ --> E([END])
    FB --> E
```

**Grounding validator** (`graphs/grounding.py`):
- every `metric_id` must exist in the snapshot;
- every number in the text must match a metric value (±3% or ±1 for rounding). The only exceptions are
  small counts/days (≤ 31), years and round percentage targets (5%–50%);
- `estimated_monthly_saving` must come from a `cut20_saving_*` or `over_budget_*` metric.

Violations are sent back to the model as feedback. After two failed repairs, the user gets deterministic
template advice and a visible `degraded` flag, never unverified numbers.

**Why deterministic retrieval instead of tool-calling?** Free-form tool use with a 7B model is less
predictable. Keyword routing to fixed data functions is reliable, testable and fast. Tool-calling is a
roadmap item.

**State & persistence:** state is JSON-serializable. Chat threads are persisted by `AsyncSqliteSaver`
(`thread_id`), and `history` uses an `operator.add` reducer. Per-turn fields are reset on each invocation.

## 6. Failure handling

| Failure | Where handled | Result |
|---|---|---|
| Ollama unreachable / timeout / 429 / 5xx | `OllamaProvider` retries (3 attempts, exponential backoff + jitter) | Then `LLMUnavailableError` / `LLMTimeoutError` |
| Model not pulled (404) | `OllamaProvider`, **not retried** | `LLMConfigError` with "ollama pull" hint |
| Malformed / schema-invalid JSON | Graph repair loop with feedback | Then fallback (review queue / template) |
| LLM down during import | `CategorizeGraph.degrade_remaining` | Import succeeds, items go to the review queue, `degraded=true` |
| LLM down during review/chat | `CoachGraph.fallback` | Template advice, `degraded=true` |
| LLM down on explain | API boundary | HTTP 503 `llm_unavailable` (504 for timeout) |
| Bad CSV | `statement_parser` | HTTP 422 with line numbers |

## 7. Data model

`ImportBatch` 1─* `Transaction` (dedup hash unique) · `MerchantRule` (pattern unique, source) ·
`Budget` (one standing monthly limit per category) · `Anomaly` (fingerprint unique, JSON evidence) ·
`UserProfile` (single row).

## 8. Known trade-offs

- **Floats for money** keep the POC simple. A production version should use `Decimal` or integer minor units.
- **Synchronous import**: a full-statement import blocks while the LLM categorizes (about 1–2 minutes on a
  first run). A background job queue with progress polling is the next step.
- **LLM confidence is self-reported** and not calibrated. The threshold is a pragmatic routing signal,
  validated by the eval script.
- **No migrations** (tables are created on startup). Alembic would be added before any schema change.
