"""Transaction and import-batch persistence."""

from collections.abc import Sequence

from sqlalchemy import func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.domain.enums import Category, CategorySource
from finance_coach.domain.models import ImportBatch, Transaction
from finance_coach.domain.periods import month_bounds, period_of
from finance_coach.domain.views import TxnView


class TransactionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def existing_hashes(self, hashes: Sequence[str]) -> set[str]:
        if not hashes:
            return set()
        result = await self._session.exec(
            select(Transaction.dedup_hash).where(col(Transaction.dedup_hash).in_(list(hashes)))
        )
        return set(result.all())

    def add_all(self, txns: Sequence[Transaction]) -> None:
        self._session.add_all(txns)

    async def get(self, txn_id: int) -> Transaction | None:
        return await self._session.get(Transaction, txn_id)

    async def list_pending(self) -> list[Transaction]:
        result = await self._session.exec(
            select(Transaction).where(Transaction.category_source == CategorySource.PENDING)
        )
        return list(result.all())

    async def list_by_merchant(self, merchant: str) -> list[Transaction]:
        result = await self._session.exec(select(Transaction).where(Transaction.merchant == merchant))
        return list(result.all())

    async def list_views(self) -> list[TxnView]:
        """All categorized transactions as lightweight views (single-user data volumes are small)."""
        result = await self._session.exec(
            select(Transaction)
            .where(Transaction.category_source != CategorySource.PENDING)
            .order_by(col(Transaction.booked_on), col(Transaction.id))
        )
        return [
            TxnView(id=t.id or 0, booked_on=t.booked_on, amount=t.amount, merchant=t.merchant, category=t.category)
            for t in result.all()
        ]

    async def search(
        self,
        *,
        period: str | None,
        category: Category | None,
        needs_review: bool | None,
        text: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Transaction], int]:
        query = select(Transaction)
        if period:
            start, end = month_bounds(period)
            query = query.where(Transaction.booked_on >= start, Transaction.booked_on <= end)
        if category:
            query = query.where(Transaction.category == category)
        if needs_review is not None:
            query = query.where(Transaction.needs_review == needs_review)
        if text:
            pattern = f"%{text.lower()}%"
            query = query.where(
                col(Transaction.merchant).like(pattern) | func.lower(Transaction.raw_description).like(pattern)
            )
        total = (await self._session.exec(select(func.count()).select_from(query.subquery()))).one()
        rows = await self._session.exec(
            query.order_by(col(Transaction.booked_on).desc(), col(Transaction.id).desc()).offset(offset).limit(limit)
        )
        return list(rows.all()), int(total)

    async def periods(self) -> list[str]:
        result = await self._session.exec(select(col(Transaction.booked_on)).distinct())
        return sorted({period_of(d) for d in result.all()})

    async def merchants(self) -> list[str]:
        result = await self._session.exec(select(Transaction.merchant).distinct())
        return sorted(result.all())


class ImportBatchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, batch: ImportBatch) -> ImportBatch:
        self._session.add(batch)
        await self._session.flush()
        return batch

    async def list_recent(self, limit: int = 20) -> list[ImportBatch]:
        result = await self._session.exec(select(ImportBatch).order_by(col(ImportBatch.id).desc()).limit(limit))
        return list(result.all())
