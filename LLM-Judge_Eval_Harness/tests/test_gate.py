import pytest

from eval_harness.gate import evaluate_gate

from .conftest import make_report, make_result


def _all_pass(n=10):
    return [make_result(f"c{i}") for i in range(n)]


def test_passes_without_baseline_with_warning(settings) -> None:
    gate = evaluate_gate(make_report(_all_pass()), None, settings)
    assert gate.passed and "No baseline" in gate.warnings[0]


def test_pass_rate_below_minimum(settings) -> None:
    results = _all_pass(8) + [make_result("x", False), make_result("y", False)]
    gate = evaluate_gate(make_report(results), None, settings)
    assert not gate.passed and "Pass rate 80%" in gate.reasons[0]


def test_critical_failure(settings) -> None:
    results = _all_pass(9) + [make_result("crit", False, critical=True)]
    gate = evaluate_gate(make_report(results), None, settings)
    assert not gate.passed and any("Critical" in r for r in gate.reasons)


def test_errored_case_fails_gate(settings) -> None:
    results = _all_pass(9) + [make_result("e", False, error="judge: bad")]
    gate = evaluate_gate(make_report(results), None, settings)
    assert any("errored" in r for r in gate.reasons)


def test_single_regression_fails(settings) -> None:
    baseline = make_report(_all_pass(), "base")
    current = make_report(_all_pass(9) + [make_result("c9", False)])
    gate = evaluate_gate(current, baseline, settings)
    assert not gate.passed
    assert gate.regressed_cases == ["c9"]
    assert gate.pass_rate_delta == pytest.approx(-0.1)
    assert gate.baseline_run_id == "base"


def test_fixed_case_reported(settings) -> None:
    baseline = make_report(_all_pass(9) + [make_result("c9", False)], "base")
    gate = evaluate_gate(make_report(_all_pass()), baseline, settings)
    assert gate.passed and gate.fixed_cases == ["c9"]


def test_mean_score_drop(settings) -> None:
    baseline = make_report(_all_pass(), "base")
    current = make_report([make_result(f"c{i}", score=0.9) for i in range(10)])
    gate = evaluate_gate(current, baseline, settings)
    assert not gate.passed and any("Mean judge score dropped 0.10" in r for r in gate.reasons)


@pytest.mark.parametrize("field", ["dataset_hash", "judge_prompt_hash"])
def test_incomparable_baseline(settings, field) -> None:
    baseline = make_report(_all_pass(), "base")
    current = make_report(_all_pass(), **{field: "changed"})
    assert not evaluate_gate(current, baseline, settings).passed


def test_model_digest_change_is_warning_only(settings) -> None:
    baseline = make_report(_all_pass(), "base")
    gate = evaluate_gate(make_report(_all_pass(), sut_model_digest="new"), baseline, settings)
    assert gate.passed and any("SUT model digest" in w for w in gate.warnings)


def test_subset_compares_common_cases(settings) -> None:
    baseline = make_report(_all_pass(9) + [make_result("c9", False)], "base")
    gate = evaluate_gate(make_report([make_result("c0"), make_result("c1")]), baseline, settings)
    assert gate.passed and gate.pass_rate_delta == 0


def test_unstable_cases_warned(settings) -> None:
    results = _all_pass(9) + [make_result("u", agreement=2 / 3)]
    gate = evaluate_gate(make_report(results), None, settings)
    assert gate.passed and gate.unstable_cases == ["u"]
