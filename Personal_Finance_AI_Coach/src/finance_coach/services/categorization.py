"""Categorization use-cases: run the CategorizeGraph on pending transactions and learn from corrections."""

import logging
from collections import defaultdict
from statistics import median

from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.core.config import Settings
from finance_coach.core.errors import NotFoundError
from finance_coach.domain.enums import CategorySource, RuleSource
from finance_coach.domain.models import Transaction
from finance_coach.domain.schemas import CategorizationSummary, CategoryUpdate, CategoryUpdateResult
from finance_coach.graphs.categorize import CategorizeGraph, MerchantContext, RuleView
from finance_coach.repositories.rules import MerchantRuleRepository
from finance_coach.repositories.transactions import TransactionRepository

logger = logging.getLogger(__name__)


def build_merchant_contexts(txns: list[Transaction]) -> list[MerchantContext]:
    """Group transactions per normalized merchant into compact, privacy-minimal LLM context."""
    grouped: dict[str, list[Transaction]] = defaultdict(list)
    for t in txns:
        grouped[t.merchant].append(t)
    contexts = []
    for idx, (merchant, items) in enumerate(sorted(grouped.items()), start=1):
        outflows = sum(1 for t in items if t.amount < 0)
        contexts.append(
            MerchantContext(
                id=idx,
                merchant=merchant,
                example=items[0].raw_description[:80],
                direction="out" if outflows >= len(items) / 2 else "in",
                typical_amount=round(median(abs(t.amount) for t in items), 2),
                count=len(items),
            )
        )
    return contexts


class CategorizationService:
    def __init__(self, session: AsyncSession, graph: CategorizeGraph, settings: Settings) -> None:
        self._session = session
        self._graph = graph
        self._settings = settings
        self._txns = TransactionRepository(session)
        self._rules = MerchantRuleRepository(session)

    async def categorize_pending(self) -> CategorizationSummary:
        """Categorize every PENDING transaction (rules/cache first, LLM for the rest)."""
        pending = await self._txns.list_pending()
        if not pending:
            return CategorizationSummary()
        contexts = build_merchant_contexts(pending)
        rules = [RuleView(r.merchant_pattern, r.category, r.source) for r in await self._rules.list_all()]
        outcome = await self._graph.run(contexts, rules)

        for t in pending:
            decision = outcome.decisions[t.merchant]
            t.category = decision.category
            t.category_source = decision.source
            t.confidence = decision.confidence
            t.category_reason = decision.reason
            t.needs_review = decision.needs_review
            self._session.add(t)
        # Cache confident LLM answers so the same merchant never needs the LLM again.
        for decision in outcome.decisions.values():
            if decision.source == CategorySource.LLM and not decision.needs_review:
                await self._rules.upsert(decision.merchant, decision.category, RuleSource.LLM)
        await self._session.commit()

        sources = [d.source for d in outcome.decisions.values()]
        summary = CategorizationSummary(
            merchants_total=len(contexts),
            by_rule=sources.count(CategorySource.RULE),
            by_cache=sources.count(CategorySource.CACHE),
            by_llm=sources.count(CategorySource.LLM),
            needs_review=sum(1 for d in outcome.decisions.values() if d.needs_review),
            llm_calls=outcome.llm_calls,
            degraded=outcome.degraded_reason is not None,
            degraded_reason=outcome.degraded_reason,
        )
        logger.info("categorization_done %s", summary.model_dump())
        return summary

    async def set_category(self, txn_id: int, update: CategoryUpdate) -> CategoryUpdateResult:
        """Apply a user correction and (optionally) learn it as a merchant rule."""
        txn = await self._txns.get(txn_id)
        if txn is None:
            raise NotFoundError(f"Transaction {txn_id} not found")
        targets = [txn]
        if update.apply_to_merchant:
            await self._rules.upsert(txn.merchant, update.category, RuleSource.USER)
            targets += [
                t
                for t in await self._txns.list_by_merchant(txn.merchant)
                if t.id != txn.id and t.category_source != CategorySource.USER
            ]
        for t in targets:
            t.category = update.category
            t.category_source = CategorySource.USER
            t.confidence = 1.0
            t.category_reason = "Set by user"
            t.needs_review = False
            self._session.add(t)
        await self._session.commit()
        return CategoryUpdateResult(
            updated_transaction_ids=[t.id for t in targets if t.id is not None], rule_created=update.apply_to_merchant
        )
