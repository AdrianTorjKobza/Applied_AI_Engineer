"""EvalService: runs the golden cases through the LangGraph eval graph."""

import asyncio
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx

from eval_harness.clients.ollama import OllamaClient, build_http_client, normalize_model_name
from eval_harness.config import Settings
from eval_harness.dataset import dataset_hash, load_cases, select_cases
from eval_harness.errors import PreflightError
from eval_harness.graph import build_case_graph
from eval_harness.judge import LLMJudge
from eval_harness.prompts import PromptLibrary
from eval_harness.schemas import CaseResult, GoldenCase, RunManifest, RunReport
from eval_harness.sut import PromptSUT


def new_run_id() -> str:
    return f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"


def current_git_sha() -> str:
    """Commit being evaluated: GITHUB_SHA in CI, otherwise the local HEAD."""
    if sha := os.environ.get("GITHUB_SHA"):
        return sha[:12]
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            capture_output=True, text=True, timeout=5, check=True,
        )
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def load_selected_cases(
    settings: Settings, prompts: PromptLibrary, ids: Iterable[str] = (), tags: Iterable[str] = ()
) -> list[GoldenCase]:
    """Validate the full dataset against the prompt template, then apply filters."""
    cases = load_cases(
        settings.dataset_path,
        expected_count=settings.expected_case_count,
        required_variables=prompts.sut_variables(),
    )
    return select_cases(cases, ids, tags)


class EvalService:
    """Loads cases, checks Ollama, runs every case and assembles a ``RunReport``."""

    def __init__(self, settings: Settings, client: OllamaClient, prompts: PromptLibrary) -> None:
        self._s = settings
        self._client = client
        self._prompts = prompts

    def load_cases(self, ids: Iterable[str] = (), tags: Iterable[str] = ()) -> list[GoldenCase]:
        return load_selected_cases(self._s, self._prompts, ids, tags)

    async def preflight(self) -> tuple[str, str]:
        """Verify both models are pulled and return their digests."""
        models = await self._client.list_models()
        available = {normalize_model_name(name): digest for name, digest in models.items()}
        digests = []
        for model in (self._s.sut_model, self._s.judge_model):
            digest = available.get(normalize_model_name(model))
            if digest is None:
                raise PreflightError(
                    f"Model '{model}' is not available in Ollama. Run: ollama pull {model}"
                )
            digests.append(digest)
        return digests[0], digests[1]

    async def run(
        self, ids: Iterable[str] = (), tags: Iterable[str] = (), run_id: str | None = None
    ) -> RunReport:
        cases = self.load_cases(ids, tags)  # validate before touching Ollama
        sut_digest, judge_digest = await self.preflight()

        sut = PromptSUT(self._client, self._s.sut_model, self._prompts)
        judge = LLMJudge(
            self._client, self._s.judge_model, self._prompts,
            votes=self._s.judge_votes, base_seed=self._s.seed,
        )
        graph = build_case_graph(sut, judge)

        started = time.perf_counter()
        # Concurrency is capped inside OllamaClient, so all cases can be scheduled at once.
        results = await asyncio.gather(*(self._evaluate(graph, case) for case in cases))
        duration = time.perf_counter() - started

        manifest = RunManifest(
            git_sha=current_git_sha(),
            sut_model=self._s.sut_model,
            judge_model=self._s.judge_model,
            sut_model_digest=sut_digest,
            judge_model_digest=judge_digest,
            prompt_hash=self._prompts.sut_hash,
            judge_prompt_hash=self._prompts.judge_hash,
            dataset_hash=dataset_hash(self._s.dataset_path),
            judge_votes=self._s.judge_votes,
            temperature=self._s.temperature,
            seed=self._s.seed,
            num_ctx=self._s.num_ctx,
        )
        return RunReport(
            run_id=run_id or new_run_id(),
            created_at=datetime.now(UTC),
            duration_s=round(duration, 2),
            manifest=manifest,
            results=list(results),
        )

    @staticmethod
    async def _evaluate(graph: Any, case: GoldenCase) -> CaseResult:
        started = time.perf_counter()
        final_state = await graph.ainvoke({"case": case})
        result: CaseResult = final_state["result"]
        latency_ms = int((time.perf_counter() - started) * 1000)
        return result.model_copy(update={"latency_ms": latency_ms})


@asynccontextmanager
async def open_service(
    settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
) -> AsyncIterator[EvalService]:
    """Create an ``EvalService`` and close its HTTP resources afterwards.

    ``transport`` lets tests swap in ``httpx.MockTransport``.
    """
    async with build_http_client(settings, transport) as http:
        client = OllamaClient(http, settings)
        yield EvalService(settings, client, PromptLibrary(settings.prompts_dir))
