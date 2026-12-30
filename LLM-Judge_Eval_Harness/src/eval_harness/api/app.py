"""Thin FastAPI layer over the same pipeline the CLI uses.

Runs execute in the background, one at a time, because a local Ollama is the bottleneck.
"""

import asyncio
import logging
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from eval_harness.clients.ollama import OllamaClient, build_http_client, normalize_model_name
from eval_harness.config import Settings
from eval_harness.errors import HarnessError
from eval_harness.pipeline import execute_run
from eval_harness.runner import new_run_id
from eval_harness.schemas import GateDecision, RunReport
from eval_harness.store import RunStore, RunSummary

logger = logging.getLogger(__name__)


class RunRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    compare_baseline: bool = True


class RunStatus(BaseModel):
    run_id: str
    status: Literal["queued", "running", "completed", "failed"]
    error: str | None = None
    gate: GateDecision | None = None
    report: RunReport | None = None


def create_app(
    settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    """Build the API. ``transport`` lets tests mock Ollama."""
    cfg = settings or Settings()
    app = FastAPI(title="Prompt Eval Harness", version="0.1.0")
    jobs: dict[str, RunStatus] = {}
    tasks: set[asyncio.Task[None]] = set()
    lock = asyncio.Lock()

    async def _execute(run_id: str, request: RunRequest) -> None:
        async with lock:
            jobs[run_id] = RunStatus(run_id=run_id, status="running")
            try:
                outcome = await execute_run(
                    cfg,
                    ids=request.ids,
                    tags=request.tags,
                    baseline_path=cfg.baseline_path if request.compare_baseline else None,
                    out_dir=cfg.reports_dir / run_id,
                    run_id=run_id,
                    transport=transport,
                )
            except HarnessError as exc:
                logger.error("Run %s failed: %s", run_id, exc)
                jobs[run_id] = RunStatus(run_id=run_id, status="failed", error=str(exc))
                return
            jobs[run_id] = RunStatus(
                run_id=run_id, status="completed", gate=outcome.gate, report=outcome.report
            )

    @app.get("/health")
    async def health() -> dict[str, object]:
        try:
            async with build_http_client(cfg, transport) as http:
                models = {
                    normalize_model_name(m) for m in await OllamaClient(http, cfg).list_models()
                }
        except HarnessError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
        return {
            "ollama": "reachable",
            "sut_model_available": normalize_model_name(cfg.sut_model) in models,
            "judge_model_available": normalize_model_name(cfg.judge_model) in models,
        }

    @app.post("/runs", status_code=status.HTTP_202_ACCEPTED)
    async def start_run(request: RunRequest) -> RunStatus:
        if lock.locked() or any(j.status in ("queued", "running") for j in jobs.values()):
            raise HTTPException(status.HTTP_409_CONFLICT, "A run is already in progress")
        run_id = new_run_id()
        jobs[run_id] = RunStatus(run_id=run_id, status="queued")
        task = asyncio.create_task(_execute(run_id, request))
        tasks.add(task)  # keep a reference so the task is not garbage-collected
        task.add_done_callback(tasks.discard)
        return jobs[run_id]

    @app.get("/runs/{run_id}")
    async def get_run(run_id: str) -> RunStatus:
        if run_id in jobs:
            return jobs[run_id]
        stored = RunStore(cfg.history_db_path).get(run_id)
        if stored is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        report, gate = stored
        return RunStatus(run_id=run_id, status="completed", report=report, gate=gate)

    @app.get("/runs")
    async def list_runs(limit: int = 20) -> list[RunSummary]:
        return RunStore(cfg.history_db_path).recent(min(max(limit, 1), 200))

    return app
