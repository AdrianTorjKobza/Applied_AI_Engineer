import xml.etree.ElementTree as ET

from eval_harness.gate import evaluate_gate
from eval_harness.reporting import load_report, publish_step_summary, write_reports
from eval_harness.store import RunStore

from .conftest import make_report, make_result


def _fixture(settings):
    report = make_report([
        make_result("ok"),
        make_result("bad", False, critical=True),
        make_result("err", False, error="judge: x"),
    ])
    return report, evaluate_gate(report, None, settings)


def test_write_reports(settings, tmp_path) -> None:
    report, gate = _fixture(settings)
    paths = write_reports(report, gate, tmp_path / "out")
    assert set(paths) == {"run", "gate", "summary", "junit"}
    assert load_report(paths["run"]).run_id == report.run_id

    summary = paths["summary"].read_text(encoding="utf-8")
    assert "FAILED" in summary and "`bad`" in summary and "Critical case(s) failed" in summary

    suite = ET.parse(paths["junit"]).getroot()
    assert suite.get("tests") == "3"
    assert suite.get("failures") == "1"
    assert suite.get("errors") == "1"


def test_step_summary(monkeypatch, tmp_path) -> None:
    target = tmp_path / "summary.md"
    assert publish_step_summary("x") is False
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    assert publish_step_summary("# hello") is True
    assert "# hello" in target.read_text(encoding="utf-8")


def test_store_roundtrip(settings) -> None:
    report, gate = _fixture(settings)
    store = RunStore(settings.history_db_path)
    store.save(report, gate)
    runs = store.recent()
    assert len(runs) == 1 and runs[0].run_id == report.run_id and not runs[0].gate_passed
    loaded = store.get(report.run_id)
    assert loaded is not None and loaded[0].total == 3
    assert store.get("missing") is None
