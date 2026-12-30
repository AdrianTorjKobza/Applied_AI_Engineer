"""Report rendering: JSON, Markdown summary and JUnit XML."""

import os
import xml.etree.ElementTree as ET
from pathlib import Path

from pydantic import ValidationError

from eval_harness.errors import ConfigurationError
from eval_harness.schemas import CaseResult, GateDecision, RunReport

_MAX_TEXT = 1200


def load_report(path: Path) -> RunReport:
    """Read a ``run.json`` or baseline file."""
    if not path.is_file():
        raise ConfigurationError(f"Report not found: {path}")
    try:
        return RunReport.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise ConfigurationError(f"Invalid report file {path}:\n{exc}") from exc


def _cell(text: str | None, limit: int = 160) -> str:
    """Make text safe for a Markdown table cell."""
    if not text:
        return ""
    flat = " ".join(text.split()).replace("|", "\\|")
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _truncate(text: str | None) -> str:
    if not text:
        return ""
    return text if len(text) <= _MAX_TEXT else text[:_MAX_TEXT] + "…"


def _status(result: CaseResult) -> str:
    if result.error:
        return "⚠️ ERROR"
    return "✅ PASS" if result.passed else "❌ FAIL"


def _delta(value: float | None, percent: bool = False) -> str:
    if value is None:
        return "–"
    return f"{value:+.0%}" if percent else f"{value:+.2f}"


def render_summary(report: RunReport, gate: GateDecision) -> str:
    """Markdown summary for humans and the GitHub job summary."""
    m = report.manifest
    verdict = "✅ PASSED" if gate.passed else "❌ FAILED"
    lines = [
        f"# Prompt eval: {verdict}",
        "",
        "| Metric | Value | Change vs baseline |",
        "|---|---|---|",
        f"| Pass rate | {report.passed_count}/{report.total} ({report.pass_rate:.0%}) "
        f"| {_delta(gate.pass_rate_delta, percent=True)} |",
        f"| Mean judge score | {report.mean_score:.2f} | {_delta(gate.mean_score_delta)} |",
        f"| Run | `{report.run_id}` | baseline `{gate.baseline_run_id or 'none'}` |",
        f"| Models | SUT `{m.sut_model}`, judge `{m.judge_model}` ({m.judge_votes} votes) | |",
        f"| Hashes | prompt `{m.prompt_hash}`, judge `{m.judge_prompt_hash}`, "
        f"dataset `{m.dataset_hash}` | |",
        f"| Commit / duration | `{m.git_sha}` / {report.duration_s:.1f}s | |",
        "",
    ]
    if gate.reasons:
        lines += ["## Why the gate failed", "", *[f"- {r}" for r in gate.reasons], ""]
    if gate.warnings:
        lines += ["## Warnings", "", *[f"- {w}" for w in gate.warnings], ""]

    regressed, fixed = set(gate.regressed_cases), set(gate.fixed_cases)
    lines += [
        "## Cases",
        "",
        "| Case | Result | Score | Votes agreeing | Critical | Change | Judge reasoning |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in report.results:
        change = (
            "🔻 regressed" if r.case_id in regressed else "🔺 fixed" if r.case_id in fixed else ""
        )
        agreeing = f"{round(r.agreement * r.votes)}/{r.votes}" if r.votes else "–"
        lines.append(
            f"| `{r.case_id}` | {_status(r)} | {r.score:.2f} | {agreeing}"
            f"{' ⚖️' if r.unstable else ''} | {'yes' if r.critical else ''} | {change} "
            f"| {_cell(r.error or r.reasoning)} |"
        )

    attention = [r for r in report.results if not r.passed or r.unstable]
    if attention:
        lines += ["", "## Details for failed, errored and unstable cases", ""]
        for r in attention:
            lines += [
                f"### `{r.case_id}` ({_status(r)})",
                "",
                f"**Judge reasoning:** {r.reasoning or r.error or '–'}",
                "",
                "<details><summary>Model output</summary>",
                "",
                "```text",
                _truncate(r.output) or "(no output)",
                "```",
                "",
                "</details>",
                "",
            ]
    return "\n".join(lines).rstrip() + "\n"


def render_junit(report: RunReport) -> str:
    """JUnit XML so CI systems can show per-case results."""
    failures = sum(1 for r in report.results if not r.passed and not r.error)
    errors = sum(1 for r in report.results if r.error)
    suite = ET.Element(
        "testsuite",
        name="prompt-eval",
        tests=str(report.total),
        failures=str(failures),
        errors=str(errors),
        time=f"{report.duration_s:.2f}",
    )
    for r in report.results:
        case = ET.SubElement(
            suite, "testcase", classname="golden", name=r.case_id, time=f"{r.latency_ms / 1000:.2f}"
        )
        if r.error:
            ET.SubElement(case, "error", message=r.error[:200]).text = r.error
        elif not r.passed:
            ET.SubElement(case, "failure", message=f"score={r.score:.2f}").text = r.reasoning or ""
        if r.output:
            ET.SubElement(case, "system-out").text = _truncate(r.output)
    ET.indent(suite)
    return ET.tostring(suite, encoding="unicode", xml_declaration=True) + "\n"


def write_reports(report: RunReport, gate: GateDecision, out_dir: Path) -> dict[str, Path]:
    """Write run.json, gate.json, summary.md and junit.xml. Returns their paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "run": (out_dir / "run.json", report.model_dump_json(indent=2)),
        "gate": (out_dir / "gate.json", gate.model_dump_json(indent=2)),
        "summary": (out_dir / "summary.md", render_summary(report, gate)),
        "junit": (out_dir / "junit.xml", render_junit(report)),
    }
    for path, content in files.values():
        path.write_text(content, encoding="utf-8")
    return {name: path for name, (path, _) in files.items()}


def publish_step_summary(markdown: str) -> bool:
    """Append to the GitHub Actions job summary when running in Actions."""
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return False
    with open(target, "a", encoding="utf-8") as fh:
        fh.write(markdown + "\n")
    return True
