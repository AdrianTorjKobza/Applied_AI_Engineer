"""Shared fixtures and builders. Ollama is always mocked with httpx.MockTransport."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from eval_harness.config import Settings
from eval_harness.schemas import CaseResult, GoldenCase, RunManifest, RunReport

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_DIGEST = "sha256:abc123"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's EVAL_* variables and GitHub env out of tests."""
    import os

    for key in list(os.environ):
        if key.startswith("EVAL_") or key in ("GITHUB_STEP_SUMMARY", "GITHUB_SHA"):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        retry_backoff_s=0,
        retry_max_wait_s=0,
        prompts_dir=PROJECT_ROOT / "prompts",
        dataset_path=PROJECT_ROOT / "golden" / "cases.yaml",
        baseline_path=tmp_path / "baselines" / "main.json",
        reports_dir=tmp_path / "reports",
        history_db_path=tmp_path / ".eval" / "history.db",
    )


def make_case(case_id: str = "case-1", *, critical: bool = False, **kw: Any) -> GoldenCase:
    return GoldenCase(
        id=case_id,
        inputs=kw.pop("inputs", {"customer_message": "hello"}),
        reference=kw.pop("reference", "reference answer"),
        rubric=kw.pop("rubric", "PASS only if the answer is helpful and correct."),
        critical=critical,
        **kw,
    )


def make_result(
    case_id: str, passed: bool = True, *, score: float | None = None, critical: bool = False,
    agreement: float = 1.0, error: str | None = None,
) -> CaseResult:
    return CaseResult(
        case_id=case_id, passed=passed, score=score if score is not None else float(passed),
        agreement=agreement, votes=3, critical=critical, error=error,
    )


def make_report(results: list[CaseResult], run_id: str = "run-1", **manifest: Any) -> RunReport:
    base = dict(
        git_sha="abc", sut_model="qwen2.5:7b", judge_model="qwen2.5:7b",
        sut_model_digest="d1", judge_model_digest="d1", prompt_hash="p1",
        judge_prompt_hash="j1", dataset_hash="ds1", judge_votes=3, temperature=0.0,
        seed=42, num_ctx=4096,
    )
    base.update(manifest)
    return RunReport(
        run_id=run_id, created_at=datetime.now(UTC), duration_s=1.0,
        manifest=RunManifest(**base), results=results,
    )


def chat_response(content: str) -> httpx.Response:
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})


def tags_response(*models: str) -> httpx.Response:
    return httpx.Response(
        200, json={"models": [{"name": m, "model": m, "digest": MODEL_DIGEST} for m in models]}
    )


def verdict_json(passed: bool = True, score: float = 1.0, reasoning: str = "All met.") -> str:
    return json.dumps({"reasoning": reasoning, "passed": passed, "score": score})


def fake_ollama(
    judge: Callable[[dict[str, Any]], str] | None = None,
    models: tuple[str, ...] = ("qwen2.5:7b",),
) -> httpx.MockTransport:
    """Mock Ollama: SUT calls get a canned answer, judge calls (with ``format``) a verdict."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return tags_response(*models)
        payload = json.loads(request.content)
        if "format" in payload:
            return chat_response(judge(payload) if judge else verdict_json())
        return chat_response("Here is a helpful answer from Nimbus.")

    return httpx.MockTransport(handler)
