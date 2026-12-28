"""Merchant rules (user/seed rules and the LLM decision cache)."""

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.domain.enums import Category, RuleSource
from finance_coach.domain.models import MerchantRule

# Higher wins: a user decision is never overwritten by a seed rule or the LLM cache.
_PRECEDENCE = {RuleSource.LLM: 0, RuleSource.SEED: 1, RuleSource.USER: 2}


class MerchantRuleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self) -> list[MerchantRule]:
        return list((await self._session.exec(select(MerchantRule))).all())

    async def count(self) -> int:
        return len(await self.list_all())

    async def upsert(self, pattern: str, category: Category, source: RuleSource) -> bool:
        """Create or update a rule respecting precedence. Returns True if anything changed."""
        existing = (
            await self._session.exec(select(MerchantRule).where(MerchantRule.merchant_pattern == pattern))
        ).first()
        if existing is None:
            self._session.add(MerchantRule(merchant_pattern=pattern, category=category, source=source))
            return True
        if _PRECEDENCE[source] < _PRECEDENCE[existing.source]:
            return False
        existing.category, existing.source = category, source
        self._session.add(existing)
        return True
