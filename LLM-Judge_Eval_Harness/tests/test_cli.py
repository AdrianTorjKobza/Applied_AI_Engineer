import httpx
import pytest
from typer.testing import CliRunner

from eval_harness import cli, runner

from .conftest import fake_ollama, make_report, make_result

invoke = CliRunner().invoke


@pytest.fixture
def env(settings, monkeypatch):
    """Point the CLI at temp paths via EVAL_* variables, like a user's .env would."""
    for key in ("prompts_dir", "dataset_path", "baseline_path", "reports_dir", "history_db_path"):
        monkeypatch.setenv(f"EVAL_{key.upper()}", str(getattr(settings, key)))
    monkeypatch.setenv("EVAL_RETRY_BACKOFF_S", "0")
    monkeypatch.chdir(settings.reports_dir.parent)
    return settings


def _mock_ollama(monkeypatch, transport: httpx.MockTransport) -> None:
    original = runner.build_http_client
    monkeypatch.setattr(runner, "build_http_client", lambda s, t=None: original(s, transport))
    monkeypatch.setattr(cli, "build_http_client", lambda s, t=None: original(s, transport))


def test_validate(env) -> None:
    result = invoke(cli.app, ["validate"])
    assert result.exit_code == 0, result.output
    assert "OK: 10 cases (4 critical)" in result.output


def test_run_then_promote_then_run_again(env, monkeypatch) -> None:
    _mock_ollama(monkeypatch, fake_ollama())
    first = invoke(cli.app, ["run"])
    assert first.exit_code == 0, first.output
    assert "GATE PASSED" in first.output

    promoted = invoke(cli.app, ["promote", str(env.reports_dir / "run.json")])
    assert promoted.exit_code == 0 and env.baseline_path.exists()

    second = invoke(cli.app, ["run"])
    assert second.exit_code == 0 and "Baseline:" in second.output
    assert "run_id" not in invoke(cli.app, ["history"]).output  # human table, not JSON


def test_run_ollama_down_exits_2(env, monkeypatch) -> None:
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    _mock_ollama(monkeypatch, httpx.MockTransport(refuse))
    result = invoke(cli.app, ["run", "--no-compare"])
    assert result.exit_code == 2


def test_compare_detects_regression(env, tmp_path) -> None:
    base = tmp_path / "base.json"
    cur = tmp_path / "cur.json"
    base.write_text(make_report([make_result("a"), make_result("b")], "b1").model_dump_json())
    cur.write_text(make_report([make_result("a"), make_result("b", False)]).model_dump_json())
    result = invoke(cli.app, ["compare", str(cur), "--baseline", str(base)])
    assert result.exit_code == 1 and "REGRESSED" in result.output


def test_health(env, monkeypatch) -> None:
    _mock_ollama(monkeypatch, fake_ollama(models=("other:1b",)))
    result = invoke(cli.app, ["health"])
    assert result.exit_code == 2 and "ollama pull qwen2.5:7b" in result.output


def test_promote_refuses_partial_run(env, tmp_path) -> None:
    run_file = tmp_path / "run.json"
    run_file.write_text(make_report([make_result("a")]).model_dump_json())
    assert invoke(cli.app, ["promote", str(run_file)]).exit_code == 2
