from finance_coach.domain.schemas import AdviceAction, AdviceInsight, LLMAdvice, LLMChatAnswer, Metric
from finance_coach.graphs.grounding import validate_grounding

METRICS = {
    m.id: m
    for m in [
        Metric(id="spend_dining", label="Dining", value=4431.28, unit="AED"),
        Metric(id="over_budget_dining", label="Over", value=2631.28, unit="AED"),
        Metric(id="savings_rate_pct", label="Savings rate", value=7.5, unit="%"),
    ]
}


def _advice(detail: str, ids: list[str] | None = None, saving: float | None = None) -> LLMAdvice:
    return LLMAdvice(
        summary="Dining is high this month.",
        insights=[AdviceInsight(title="Dining", detail=detail, metric_ids=ids or ["spend_dining"], priority="high")],
        actions=[
            AdviceAction(
                action="Cook at home twice a week.", metric_ids=["over_budget_dining"], estimated_monthly_saving=saving
            )
        ],
    )


def test_grounded_advice_passes_with_rounding() -> None:
    assert (
        validate_grounding(_advice("You spent AED 4,431 on dining, savings rate 7.5%. Aim to cut 20%."), METRICS) == []
    )


def test_fabricated_number_is_rejected() -> None:
    errors = validate_grounding(_advice("You spent AED 9,999 on dining."), METRICS)
    assert any("9,999" in e for e in errors)


def test_unknown_metric_id_is_rejected() -> None:
    assert any("Unknown metric id" in e for e in validate_grounding(_advice("ok", ids=["made_up"]), METRICS))


def test_saving_must_come_from_saving_metrics() -> None:
    assert validate_grounding(_advice("ok", saving=2631.28), METRICS) == []
    assert validate_grounding(_advice("ok", saving=500), METRICS)


def test_chat_answer_validation() -> None:
    answer = LLMChatAnswer(answer="Your savings rate is 7.5%.", metric_ids=["savings_rate_pct"])
    assert validate_grounding(answer, METRICS) == []
