"""Command-line interface.

Exit codes: 0 = gate passed, 1 = regression or quality failure, 2 = infrastructure or
configuration error.
"""

import asyncio
import logging
import shutil
from pathlib import Path
from typing import Annotated

import typer

from eval_harness.clients.ollama import OllamaClient, build_http_client, normalize_model_name
from eval_harness.config import Settings
from eval_harness.errors import HarnessError
from eval_harness.gate import evaluate_gate
from eval_harness.pipeline import execute_run
from eval_harness.prompts import PromptLibrary
from eval_harness.reporting import load_report, publish_step_summary, render_summary
from eval_harness.runner import load_selected_cases
from eval_harness.schemas import GateDecision, RunReport
from eval_harness.store import RunStore

EXIT_OK, EXIT_REGRESSION, EXIT_INFRA = 0, 1, 2

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Score AI prompts against golden cases with an LLM judge and block regressions.",
)


@app.callback()
def main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Debug logging.")] = False,
) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _settings() -> Settings:
    try:
        return Settings()
    except ValueError as exc:  # pydantic ValidationError subclasses ValueError
        typer.secho(f"Invalid configuration:\n{exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(EXIT_INFRA) from exc


def _infra_failure(exc: Exception) -> typer.Exit:
    typer.secho(f"ERROR: {exc}", fg=typer.colors.RED, err=True)
    return typer.Exit(EXIT_INFRA)


def _print_outcome(report: RunReport, gate: GateDecision) -> None:
    """Console output is plain ASCII so it renders in any Windows or Unix terminal."""
    m = report.manifest
    typer.echo(
        f"\nRun {report.run_id} | SUT {m.sut_model} | judge {m.judge_model} x{m.judge_votes} "
        f"| {report.total} cases | {report.duration_s:.1f}s\n"
    )
    regressed, fixed = set(gate.regressed_cases), set(gate.fixed_cases)
    for r in report.results:
        status = "ERROR" if r.error else "PASS " if r.passed else "FAIL "
        agreeing = f"{round(r.agreement * r.votes)}/{r.votes}" if r.votes else "-"
        flags = [
            flag
            for flag, on in (
                ("critical", r.critical),
                ("REGRESSED", r.case_id in regressed),
                ("fixed", r.case_id in fixed),
                ("unstable", r.unstable),
            )
            if on
        ]
        colour = typer.colors.GREEN if r.passed else typer.colors.RED
        typer.secho(
            f"  {status} {r.case_id:<36} score {r.score:.2f}  votes {agreeing:<4} "
            f"{' '.join(flags)}",
            fg=colour,
        )
    typer.echo(
        f"\nPass rate: {report.passed_count}/{report.total} ({report.pass_rate:.0%})   "
        f"Mean score: {report.mean_score:.2f}"
    )
    if gate.baseline_run_id:
        typer.echo(f"Baseline:  {gate.baseline_run_id}")
    for warning in gate.warnings:
        typer.secho(f"  warning: {warning}", fg=typer.colors.YELLOW)
    if gate.passed:
        typer.secho("GATE PASSED", fg=typer.colors.GREEN, bold=True)
    else:
        typer.secho("GATE FAILED", fg=typer.colors.RED, bold=True)
        for reason in gate.reasons:
            typer.secho(f"  - {reason}", fg=typer.colors.RED)


@app.command("run")
def run_command(
    compare: Annotated[
        Path | None,
        typer.Option(help="Baseline to compare against. Defaults to EVAL_BASELINE_PATH."),
    ] = None,
    no_compare: Annotated[
        bool, typer.Option("--no-compare", help="Skip the baseline comparison.")
    ] = False,
    out: Annotated[
        Path | None, typer.Option(help="Report directory. Defaults to EVAL_REPORTS_DIR.")
    ] = None,
    ids: Annotated[
        list[str] | None, typer.Option("--id", help="Run only this case id (repeatable).")
    ] = None,
    tags: Annotated[
        list[str] | None, typer.Option("--tag", help="Run only cases with this tag (repeatable).")
    ] = None,
    no_history: Annotated[
        bool, typer.Option("--no-history", help="Do not record the run in SQLite.")
    ] = False,
) -> None:
    """Run all golden cases, apply the regression gate and write reports."""
    settings = _settings()
    baseline_path = None if no_compare else (compare or settings.baseline_path)
    try:
        outcome = asyncio.run(
            execute_run(
                settings,
                ids=ids or [],
                tags=tags or [],
                baseline_path=baseline_path,
                out_dir=out,
                save_history=not no_history,
            )
        )
    except HarnessError as exc:
        raise _infra_failure(exc) from exc

    _print_outcome(outcome.report, outcome.gate)
    publish_step_summary(render_summary(outcome.report, outcome.gate))
    typer.echo("\nReports:")
    for path in outcome.artifacts.values():
        typer.echo(f"  {path}")
    raise typer.Exit(EXIT_OK if outcome.gate.passed else EXIT_REGRESSION)


@app.command()
def compare(
    current: Annotated[Path, typer.Argument(help="Run file to check, e.g. reports/run.json")],
    baseline: Annotated[
        Path | None, typer.Option(help="Baseline file. Defaults to EVAL_BASELINE_PATH.")
    ] = None,
) -> None:
    """Apply the gate to an existing run file without calling Ollama."""
    settings = _settings()
    try:
        report = load_report(current)
        base_path = baseline or settings.baseline_path
        base = load_report(base_path) if base_path.is_file() else None
    except HarnessError as exc:
        raise _infra_failure(exc) from exc
    gate = evaluate_gate(report, base, settings)
    _print_outcome(report, gate)
    raise typer.Exit(EXIT_OK if gate.passed else EXIT_REGRESSION)


@app.command()
def promote(
    run_file: Annotated[Path, typer.Argument(help="Run to promote.")] = Path("reports/run.json"),
    baseline: Annotated[
        Path | None, typer.Option(help="Destination. Defaults to EVAL_BASELINE_PATH.")
    ] = None,
    force: Annotated[bool, typer.Option(help="Promote even if cases errored.")] = False,
) -> None:
    """Make a run the new approved baseline. Commit the result in a PR."""
    settings = _settings()
    try:
        report = load_report(run_file)
    except HarnessError as exc:
        raise _infra_failure(exc) from exc
    errored = [r.case_id for r in report.results if r.error]
    if errored and not force:
        typer.secho(
            f"Refusing to promote: case(s) errored {errored}. Use --force to override.",
            fg=typer.colors.RED, err=True,
        )
        raise typer.Exit(EXIT_INFRA)
    if report.total != settings.expected_case_count and not force:
        typer.secho(
            f"Refusing to promote a partial run ({report.total}/{settings.expected_case_count} "
            "cases). Use --force to override.",
            fg=typer.colors.RED, err=True,
        )
        raise typer.Exit(EXIT_INFRA)
    target = baseline or settings.baseline_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(run_file, target)
    typer.secho(
        f"Promoted {report.run_id} ({report.passed_count}/{report.total} passed) -> {target}",
        fg=typer.colors.GREEN,
    )
    typer.echo("Next: commit the baseline file in your pull request.")


@app.command()
def validate() -> None:
    """Check the dataset and prompt files without calling Ollama."""
    settings = _settings()
    prompts = PromptLibrary(settings.prompts_dir)
    try:
        cases = load_selected_cases(settings, prompts)
        sut_hash, judge_hash = prompts.sut_hash, prompts.judge_hash
    except HarnessError as exc:
        raise _infra_failure(exc) from exc
    critical = sum(c.critical for c in cases)
    typer.secho(
        f"OK: {len(cases)} cases ({critical} critical), prompt variables "
        f"{sorted(prompts.sut_variables())}",
        fg=typer.colors.GREEN,
    )
    typer.echo(f"Prompt hash {sut_hash} | judge prompt hash {judge_hash}")


@app.command()
def health() -> None:
    """Check that Ollama is reachable and both models are pulled."""
    settings = _settings()

    async def _models() -> dict[str, str]:
        async with build_http_client(settings) as http:
            return await OllamaClient(http, settings).list_models()

    try:
        models = {normalize_model_name(k) for k in asyncio.run(_models())}
    except HarnessError as exc:
        raise _infra_failure(exc) from exc

    missing = [
        model
        for model in {settings.sut_model, settings.judge_model}
        if normalize_model_name(model) not in models
    ]
    typer.echo(f"Ollama reachable at {settings.ollama_base_url}")
    if missing:
        for model in missing:
            typer.secho(f"Missing model: {model}  ->  ollama pull {model}", fg=typer.colors.RED)
        raise typer.Exit(EXIT_INFRA)
    typer.secho(
        f"Models available: SUT {settings.sut_model}, judge {settings.judge_model}",
        fg=typer.colors.GREEN,
    )


@app.command()
def history(
    limit: Annotated[int, typer.Option(min=1, help="Number of runs to show.")] = 20,
) -> None:
    """Show recent runs from the local SQLite history."""
    settings = _settings()
    runs = RunStore(settings.history_db_path).recent(limit)
    if not runs:
        typer.echo("No runs recorded yet.")
        return
    typer.echo(f"{'run id':<28} {'commit':<13} {'prompt':<17} {'pass':>5} {'score':>6}  gate")
    for r in runs:
        typer.echo(
            f"{r.run_id:<28} {r.git_sha:<13} {r.prompt_hash:<17} {r.pass_rate:>5.0%} "
            f"{r.mean_score:>6.2f}  {'PASS' if r.gate_passed else 'FAIL'}"
        )


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Bind address.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port.")] = 8000,
) -> None:
    """Start the optional REST API (requires the 'api' extra)."""
    try:
        import uvicorn

        from eval_harness.api.app import create_app
    except ImportError as exc:
        typer.secho(
            'The API needs extra packages: pip install -e ".[api]"', fg=typer.colors.RED, err=True
        )
        raise typer.Exit(EXIT_INFRA) from exc
    uvicorn.run(create_app(_settings()), host=host, port=port)
