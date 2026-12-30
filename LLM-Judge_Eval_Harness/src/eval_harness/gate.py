"""Regression gate: a pure function from (current, baseline, policy) to a decision."""

from eval_harness.config import Settings
from eval_harness.schemas import GateDecision, RunReport


def evaluate_gate(current: RunReport, baseline: RunReport | None, policy: Settings) -> GateDecision:
    """Decide whether a prompt change is safe to deploy.

    Failing rules: any errored case, pass rate below the minimum, any failed critical case,
    more pass->fail cases than allowed, a mean score drop beyond the limit, or a baseline
    produced with a different dataset, judge prompt or vote count.
    """
    reasons: list[str] = []
    warnings: list[str] = []

    if errors := [r.case_id for r in current.results if r.error]:
        reasons.append(f"{len(errors)} case(s) errored (infra/judge): {errors}")
    if current.pass_rate < policy.min_pass_rate:
        reasons.append(
            f"Pass rate {current.pass_rate:.0%} ({current.passed_count}/{current.total}) "
            f"is below the minimum {policy.min_pass_rate:.0%}"
        )
    if critical := [r.case_id for r in current.results if r.critical and not r.passed]:
        reasons.append(f"Critical case(s) failed: {critical}")

    regressed: list[str] = []
    fixed: list[str] = []
    pass_rate_delta: float | None = None
    mean_score_delta: float | None = None

    if baseline is None:
        warnings.append("No baseline found: only absolute thresholds were applied.")
    else:
        cur_m, base_m = current.manifest, baseline.manifest
        if cur_m.dataset_hash != base_m.dataset_hash:
            reasons.append("Golden dataset changed since the baseline: promote a new baseline.")
        if cur_m.judge_prompt_hash != base_m.judge_prompt_hash:
            reasons.append("Judge prompt changed since the baseline: promote a new baseline.")
        if cur_m.judge_votes != base_m.judge_votes:
            reasons.append("Judge vote count changed since the baseline: promote a new baseline.")
        if cur_m.sut_model_digest != base_m.sut_model_digest:
            warnings.append("SUT model digest differs from the baseline.")
        if cur_m.judge_model_digest != base_m.judge_model_digest:
            warnings.append("Judge model digest differs from the baseline.")

        # Compare only the cases present in both runs (supports --id / --tag subsets).
        cur, base = current.results_by_id, baseline.results_by_id
        common = [case_id for case_id in cur if case_id in base]
        regressed = [c for c in common if base[c].passed and not cur[c].passed]
        fixed = [c for c in common if cur[c].passed and not base[c].passed]

        if common:
            n = len(common)
            pass_rate_delta = (
                sum(cur[c].passed for c in common) - sum(base[c].passed for c in common)
            ) / n
            mean_score_delta = (
                sum(cur[c].score for c in common) - sum(base[c].score for c in common)
            ) / n
            if len(regressed) > policy.max_regressed_cases:
                reasons.append(f"Regressed case(s) (pass -> fail): {regressed}")
            if -mean_score_delta > policy.max_mean_score_drop:
                reasons.append(
                    f"Mean judge score dropped {-mean_score_delta:.2f} "
                    f"(limit {policy.max_mean_score_drop:.2f})"
                )
        else:
            warnings.append("No cases in common with the baseline.")

    unstable = [r.case_id for r in current.results if r.unstable]
    if unstable:
        warnings.append(f"Judge votes split on: {unstable}. Consider tightening their rubrics.")

    return GateDecision(
        passed=not reasons,
        reasons=reasons,
        warnings=warnings,
        regressed_cases=regressed,
        fixed_cases=fixed,
        unstable_cases=unstable,
        baseline_run_id=baseline.run_id if baseline else None,
        pass_rate_delta=pass_rate_delta,
        mean_score_delta=mean_score_delta,
    )
