import re

import pytest

from finance_coach.core.config import Settings
from finance_coach.domain.enums import Category, CategorySource, RuleSource
from finance_coach.domain.schemas import CategorizationBatch, CategorizationItem
from finance_coach.graphs.categorize import CategorizeGraph, MerchantContext, RuleView
from finance_coach.llm.base import LLMUnavailableError
from finance_coach.llm.fake_provider import FakeProvider
from finance_coach.llm.prompts import PromptLibrary


def _ctx(i: int, name: str) -> MerchantContext:
    return MerchantContext(id=i, merchant=name, example=name.upper(), direction="out", typical_amount=50, count=3)


def _graph(handler, **overrides) -> tuple[CategorizeGraph, FakeProvider]:
    llm = FakeProvider(handler)
    return CategorizeGraph(llm, PromptLibrary(), Settings(**overrides)), llm


def _answer(*items: tuple[int, Category, float]) -> CategorizationBatch:
    return CategorizationBatch(
        items=[CategorizationItem(id=i, category=c, confidence=p, reason="x") for i, c, p in items]
    )


async def test_rules_short_circuit_the_llm() -> None:
    graph, llm = _graph(lambda *_: pytest.fail("LLM must not be called"))
    outcome = await graph.run([_ctx(1, "careem ride")], [RuleView("careem", Category.TRANSPORT, RuleSource.USER)])
    assert outcome.decisions["careem ride"].source == CategorySource.RULE and not llm.calls


async def test_llm_success_and_low_confidence_goes_to_review() -> None:
    graph, _ = _graph(lambda *_: _answer((1, Category.DINING, 0.95), (2, Category.OTHER, 0.3)))
    outcome = await graph.run([_ctx(1, "talabat"), _ctx(2, "mystery")], [])
    assert outcome.decisions["talabat"].category == Category.DINING
    assert not outcome.decisions["talabat"].needs_review
    assert outcome.decisions["mystery"].needs_review


async def test_malformed_output_is_repaired_with_feedback() -> None:
    replies = iter(["{not json", _answer((1, Category.DINING, 0.9))])
    graph, llm = _graph(lambda *_: next(replies))
    outcome = await graph.run([_ctx(1, "talabat")], [])
    assert outcome.decisions["talabat"].category == Category.DINING
    assert len(llm.calls) == 2 and "rejected" in llm.calls[1][0][-1]["content"]


async def test_missing_ids_exhaust_retries_then_fallback() -> None:
    graph, llm = _graph(lambda *_: _answer((1, Category.DINING, 0.9)), graph_max_repair_attempts=1)
    outcome = await graph.run([_ctx(1, "talabat"), _ctx(2, "noon")], [])
    assert len(llm.calls) == 2
    assert outcome.decisions["talabat"].source == CategorySource.LLM
    assert outcome.decisions["noon"].source == CategorySource.FALLBACK and outcome.decisions["noon"].needs_review


async def test_llm_unavailable_degrades_all_remaining_batches() -> None:
    def boom(*_):
        raise LLMUnavailableError("down")

    graph, llm = _graph(boom, categorize_batch_size=1)
    outcome = await graph.run([_ctx(1, "a"), _ctx(2, "b"), _ctx(3, "c")], [])
    assert outcome.degraded_reason == "down" and len(llm.calls) == 1
    assert all(d.needs_review for d in outcome.decisions.values())


async def test_many_batches_do_not_hit_recursion_limit() -> None:
    def by_prompt(msgs, _schema):
        ids = [int(x) for x in re.findall(r"^\| (\d+) \|", msgs[-1]["content"], flags=re.MULTILINE)]
        return _answer(*[(i, Category.OTHER, 0.9) for i in ids])

    graph, _ = _graph(by_prompt, categorize_batch_size=2)
    outcome = await graph.run([_ctx(i, f"m{i}") for i in range(1, 41)], [])
    assert len(outcome.decisions) == 40
