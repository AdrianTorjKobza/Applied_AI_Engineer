"""End-to-end run used by both the CLI and the API: run, gate, report, store."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from eval_harness.config import Settings
from eval_harness.gate import evaluate_gate
from eval_harness.reporting import load_report, write_reports
from eval_harness.runner import open_service
from eval_harness.schemas import GateDecision, RunReport
from eval_harness.store import RunStore


@dataclass(frozen=True)
class RunOutcome:
    report: RunReport
    gate: GateDecision
    artifacts: dict[str, Path] = field(default_factory=dict)


def load_baseline(path: Path | None) -> RunReport | None:
    """Load the baseline if one exists; a missing baseline is not an error."""
    if path is None or not path.is_file():
        return None
    return load_report(path)


async def execute_run(
    settings: Settings,
    *,
    ids: Iterable[str] = (),
    tags: Iterable[str] = (),
    baseline_path: Path | None = None,
    out_dir: Path | None = None,
    run_id: str | None = None,
    save_history: bool = True,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RunOutcome:
    """Run the eval, apply the gate, write reports and record history."""
    baseline = load_baseline(baseline_path)  # fail fast on a corrupt baseline
    async with open_service(settings, transport=transport) as service:
        report = await service.run(ids=ids, tags=tags, run_id=run_id)
    gate = evaluate_gate(report, baseline, settings)
    artifacts = write_reports(report, gate, out_dir or settings.reports_dir)
    if save_history:
        RunStore(settings.history_db_path).save(report, gate)
    return RunOutcome(report=report, gate=gate, artifacts=artifacts)
