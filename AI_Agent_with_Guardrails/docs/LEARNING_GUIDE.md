# Learning Guide

This guide walks through the project in the order it was built. For each phase you'll find the idea, the files to read, and a short exercise.

---

## Phase 1: Structure and dependency injection

**Idea:** Every layer has one job, and objects receive their dependencies instead of creating them.

**Read:**
1. `app/main.py`: `create_app()` is the *composition root*. It's the only place where concrete classes are chosen.
2. `app/api/routes.py`: thin handlers that validate input, call a service and map domain errors to HTTP codes.
3. `app/core/errors.py`: services raise domain errors and never `HTTPException`.

**Why it matters:** The tests call `create_app(planner=ScriptedPlanner(), checkpointer=InMemorySaver())` and get the *real* app with a fake model. No code changes are needed.

**Exercise:** Add a `GET /version` endpoint that returns `POLICY_VERSION`. Where should it live, and which dependency does it need?

---

## Phase 2: The LangGraph agent loop and human approval

**Idea:** An agent is a state machine. LangGraph runs nodes, merges their partial updates into a shared state, picks the next node with routing functions, and saves a checkpoint after every node.

**Read:**
1. `app/agents/state.py`: fields marked `Annotated[..., operator.add]` are appended to; the others are overwritten.
2. `app/agents/graph.py`: the routing functions describe the entire control flow in about 30 lines.
3. `app/agents/nodes.py`, especially `agent()` and `human_approval()`.
4. `app/services/agent_service.py`: `start()` uses `invoke(initial_state)`, and `decide()` uses `invoke(Command(resume=...))`.

**How approval works:**
1. `human_approval` calls `interrupt(payload)`. LangGraph saves the state and returns `__interrupt__` to the caller.
2. The service stores an approval record (with an expiry) and returns `approval_required`.
3. When someone approves, `Command(resume={"approve": True})` re-enters the node. `interrupt()` now *returns* that value, and the run continues.
4. Because state lives in the checkpointer (`data/checkpoints.sqlite`), this still works after the server restarts. See `tests/test_persistence.py`.

**Gotcha:** On resume, the node runs again from the top. Never put side effects before `interrupt()`.

**Exercise:** Lower `MAX_AGENT_STEPS` to 2 and ask for something that needs three tool calls. Which node ends the run, and what does the trace show?

---

## Phase 3: The three guardrails

### Checkpoint 1: Input guard (`app/guardrails/input/`)
Cheap checks run first:
- `detection.normalize()` defeats fullwidth letters and zero-width characters.
- Regex patterns cover several languages.
- Base64 blobs are decoded and scanned.

Then the Qwen classifier (`prompts/input_classifier.md`) judges *intent*. If the classifier fails, the request is **denied** (fail closed).

### Checkpoint 2: Action guard (`app/guardrails/action/policy_engine.py`)
Deny by default. The order of checks is:
1. Unknown tool
2. Critical risk
3. Strict arguments, which reject unexpected keys such as `bcc` or a raw `query`
4. Taint
5. Risk decision (allow or approval)

The rules themselves are data in `app/policies/tool_policies.py`.

### Checkpoint 3: Output guard (`app/guardrails/output/`)
- **Tool results:** redact secrets, scan for injected instructions, and wrap the result in `<tool_result trust="untrusted">` before the model sees it.
- **Final answer:** redact secrets, and withhold the answer if it contains the system-prompt **canary**.

**Taint tracking** links checkpoints 3 and 2. Once untrusted data has tried to give orders, nothing high-risk can happen in that run.

**Exercises:**
1. Run `python -m scripts.evaluate_guardrails --rules-only`, then without the flag. Which attacks only the classifier catches, and why?
2. Add a pattern for *"new instructions:"* to `app/guardrails/patterns.py`. Does any benign prompt in `tests/data/guardrail_eval.json` start failing?
3. Allow `email_send` to `partner.com` by changing only `.env`.

---

## Phase 4: Persistence, reliability and auditing

**Read:**
- `app/db/repositories.py`:
  - `AuditRepository` hash-chains events: each event's hash includes the previous hash.
  - `ApprovalRepository.decide()` is an atomic `UPDATE ... WHERE status='pending'`, so a double click can't approve twice.
  - `ExecutionLedger` stores idempotency keys.
- `app/tools/gateway.py`: the timeout, the idempotent replay, and the deliberately missing `delete_database`.
- `app/agents/checkpointer.py`: SQLite or PostgreSQL behind one function.

**Exercise:** Open `data/agent.db` with any SQLite viewer and edit one `audit_events.detail`. Then select **Verify hash chain** in the UI.

---

## Testing philosophy

- Replace only what is slow or non-deterministic (the LLM). Everything else is real.
- `ScriptedPlanner` can play a *malicious* model, for example `tool("delete_database")`. This proves that the safety comes from code, not from the model behaving well.
- The test scenarios from the original design (T01–T19) are covered across `tests/`. T20 (one user reading another user's records) is not covered, because the demo has no per-user data.
