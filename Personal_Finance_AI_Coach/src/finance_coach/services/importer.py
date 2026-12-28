"""Statement import use-case: parse -> de-duplicate -> persist -> categorize -> scan anomalies."""

import logging

from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.core.config import Settings
from finance_coach.core.errors import ImportValidationError
from finance_coach.domain.models import ImportBatch, Transaction
from finance_coach.domain.periods import period_of
from finance_coach.domain.schemas import BankProfileInfo, ImportBatchRead, ImportResult, ScanResult
from finance_coach.repositories.transactions import ImportBatchRepository, TransactionRepository
from finance_coach.services.anomalies import AnomalyService
from finance_coach.services.categorization import CategorizationService
from finance_coach.services.normalization import dedup_hash, normalize_merchant
from finance_coach.services.statement_parser import load_bank_profiles, parse_statement

logger = logging.getLogger(__name__)


class ImportService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        categorization: CategorizationService,
        anomalies: AnomalyService,
    ) -> None:
        self._session = session
        self._settings = settings
        self._categorization = categorization
        self._anomalies = anomalies
        self._txns = TransactionRepository(session)
        self._batches = ImportBatchRepository(session)

    def profiles(self) -> list[BankProfileInfo]:
        return [
            BankProfileInfo(name=p.name, display_name=p.display_name)
            for p in load_bank_profiles(self._settings.bank_profiles_dir).values()
        ]

    async def recent_batches(self) -> list[ImportBatchRead]:
        return [ImportBatchRead.model_validate(b) for b in await self._batches.list_recent()]

    async def import_statement(self, content: bytes, filename: str, profile_name: str) -> ImportResult:
        profiles = load_bank_profiles(self._settings.bank_profiles_dir)
        profile = profiles.get(profile_name)
        if profile is None:
            raise ImportValidationError(f"Unknown bank profile '{profile_name}'. Available: {sorted(profiles)}")
        rows = parse_statement(content, profile)

        occurrences: dict[tuple[str, float, str], int] = {}
        candidates: list[Transaction] = []
        for row in rows:
            key = (row.booked_on.isoformat(), row.amount, row.description)
            occurrences[key] = occurrences.get(key, 0) + 1
            candidates.append(
                Transaction(
                    account=profile.account,
                    booked_on=row.booked_on,
                    amount=row.amount,
                    currency=profile.currency,
                    raw_description=row.description,
                    merchant=normalize_merchant(row.description),
                    dedup_hash=dedup_hash(profile.account, *key, occurrence=occurrences[key]),
                )
            )
        existing = await self._txns.existing_hashes([c.dedup_hash for c in candidates])
        new = [c for c in candidates if c.dedup_hash not in existing]

        batch = await self._batches.add(
            ImportBatch(
                filename=filename[:200],
                profile=profile.name,
                rows_read=len(rows),
                inserted=len(new),
                duplicates_skipped=len(rows) - len(new),
            )
        )
        for t in new:
            t.import_batch_id = batch.id
        self._txns.add_all(new)
        await self._session.commit()
        logger.info("import_saved batch=%s inserted=%s duplicates=%s", batch.id, len(new), len(rows) - len(new))

        summary = await self._categorization.categorize_pending()
        periods = sorted({period_of(t.booked_on) for t in new})
        scan = await self._anomalies.scan(periods) if periods else ScanResult(periods=[], new=0, updated=0)
        return ImportResult(
            batch_id=batch.id or 0,
            filename=batch.filename,
            profile=profile.name,
            rows_read=len(rows),
            inserted=len(new),
            duplicates_skipped=len(rows) - len(new),
            periods=periods,
            categorization=summary,
            anomalies_new=scan.new,
        )
