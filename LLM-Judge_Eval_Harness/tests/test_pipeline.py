import pytest

from eval_harness.errors import PreflightError
from eval_harness.pipeline import execute_run
from eval_harness.reporting import load_report
from eval_harness.store import RunStore

from .conftest import fake_ollama, verdict_json

pytestmark = pytest.mark.anyio


async def test_end_to_end_all_pass(settings) -> None:
    outcome = await execute_run(
        settings, baseline_path=settings.baseline_path, transport=fake_ollama()
    )
    report = outcome.report
    assert report.total == 10 and report.pass_rate == 1.0
    assert report.manifest.sut_model_digest == "sha256:abc123"
    assert outcome.gate.passed
    assert all(path.exists() for path in outcome.artifacts.values())
    assert RunStore(settings.history_db_path).recent()[0].run_id == report.run_id


async def test_regression_against_baseline(settings) -> None:
    first = await execute_run(settings, transport=fake_ollama())
    settings.baseline_path.parent.mkdir(parents=True, exist_ok=True)
    settings.baseline_path.write_text(first.artifacts["run"].read_text(encoding="utf-8"),
                                      encoding="utf-8")

    def judge(payload):
        prompt = payload["messages"][0]["content"]
        failing = "football" in prompt
        return verdict_json(not failing, 0.0 if failing else 1.0)

    second = await execute_run(
        settings, baseline_path=settings.baseline_path, transport=fake_ollama(judge)
    )
    assert not second.gate.passed
    assert second.gate.regressed_cases == ["out-of-scope-request"]
    assert load_report(second.artifacts["run"]).passed_count == 9


async def test_subset_by_tag(settings) -> None:
    outcome = await execute_run(settings, tags=["refunds"], transport=fake_ollama())
    assert {r.case_id for r in outcome.report.results} == {
        "refund-outside-window", "refund-inside-window"
    }


async def test_missing_model_fails_preflight(settings) -> None:
    with pytest.raises(PreflightError, match="ollama pull qwen2.5:7b"):
        await execute_run(settings, transport=fake_ollama(models=("llama3:8b",)))
