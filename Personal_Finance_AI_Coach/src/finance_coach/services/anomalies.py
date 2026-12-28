"""Anomaly use-cases: deterministic scan + optional LLM explanations."""

import logging

from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.core.config import Settings
from finance_coach.core.errors import NotFoundError
from finance_coach.domain.enums import AnomalyStatus
from finance_coach.domain.models import Anomaly
from finance_coach.domain.schemas import AnomalyExplanation, AnomalyRead, ExplainResult, ScanResult
from finance_coach.llm.base import LLMError, LLMOutputError, LLMProvider
from finance_coach.llm.prompts import PromptLibrary
from finance_coach.repositories.anomalies import AnomalyRepository
from finance_coach.repositories.transactions import TransactionRepository
from finance_coach.services.aggregation import periods_with_data
from finance_coach.services.anomaly_detection import DetectorConfig, run_detectors

logger = logging.getLogger(__name__)


class AnomalyService:
    def __init__(self, session: AsyncSession, llm: LLMProvider, prompts: PromptLibrary, settings: Settings) -> None:
        self._session = session
        self._llm = llm
        self._prompts = prompts
        self._settings = settings
        self._repo = AnomalyRepository(session)
        self._txns = TransactionRepository(session)

    async def list_anomalies(self, period: str | None, status: AnomalyStatus | None) -> list[AnomalyRead]:
        return [AnomalyRead.model_validate(a) for a in await self._repo.list_filtered(period, status)]

    async def scan(self, periods: list[str] | None = None) -> ScanResult:
        """Run all detectors and upsert results by fingerprint.

        Untriaged (NEW) findings that no longer apply (e.g. after a re-categorization) are removed;
        confirmed/dismissed findings are kept as user history.
        """
        views = await self._txns.list_views()
        target = sorted(set(periods) if periods else periods_with_data(views))
        candidates = run_detectors(views, target, self._settings.today(), DetectorConfig.from_settings(self._settings))
        existing = {a.fingerprint: a for a in await self._repo.in_periods(target)}
        produced = {c.fingerprint for c in candidates}

        new = updated = 0
        for c in candidates:
            current = existing.get(c.fingerprint)
            if current is None:
                self._repo.add(
                    Anomaly(
                        fingerprint=c.fingerprint,
                        type=c.type,
                        severity=c.severity,
                        period=c.period,
                        merchant=c.merchant,
                        category=c.category,
                        transaction_ids=c.transaction_ids,
                        evidence=c.evidence,
                        summary=c.summary,
                    )
                )
                new += 1
            elif current.status == AnomalyStatus.NEW and current.summary != c.summary:
                current.severity, current.summary = c.severity, c.summary
                current.evidence, current.transaction_ids = c.evidence, c.transaction_ids
                current.explanation = current.suggested_action = None  # stale explanation
                self._repo.add(current)
                updated += 1
        for fingerprint, anomaly in existing.items():
            if fingerprint not in produced and anomaly.status == AnomalyStatus.NEW:
                await self._repo.delete(anomaly)
        await self._session.commit()
        return ScanResult(periods=target, new=new, updated=updated)

    async def update_status(self, anomaly_id: int, status: AnomalyStatus) -> AnomalyRead:
        anomaly = await self._get(anomaly_id)
        anomaly.status = status
        self._repo.add(anomaly)
        await self._session.commit()
        return AnomalyRead.model_validate(anomaly)

    async def explain(self, anomaly_id: int) -> AnomalyRead:
        """Explain one anomaly with the LLM. LLM errors propagate (mapped to 503/504 by the API)."""
        anomaly = await self._get(anomaly_id)
        await self._explain(anomaly)
        await self._session.commit()
        return AnomalyRead.model_validate(anomaly)

    async def explain_pending(self, period: str | None, limit: int = 25) -> ExplainResult:
        """Explain unexplained anomalies; stops early (degraded) if the LLM is unavailable."""
        explained = failed = 0
        for anomaly in await self._repo.unexplained(period, limit):
            try:
                await self._explain(anomaly)
                explained += 1
            except LLMOutputError:
                failed += 1
            except LLMError as exc:
                await self._session.commit()
                return ExplainResult(explained=explained, failed=failed, degraded_reason=str(exc))
        await self._session.commit()
        return ExplainResult(explained=explained, failed=failed)

    async def _get(self, anomaly_id: int) -> Anomaly:
        anomaly = await self._repo.get(anomaly_id)
        if anomaly is None:
            raise NotFoundError(f"Anomaly {anomaly_id} not found")
        return anomaly

    async def _explain(self, anomaly: Anomaly) -> None:
        txns = [t for t in [await self._txns.get(i) for i in anomaly.transaction_ids[:5]] if t is not None]
        currency = self._settings.base_currency
        messages = [
            {"role": "system", "content": self._prompts.render("anomaly_system", currency=currency)},
            {
                "role": "user",
                "content": self._prompts.render(
                    "anomaly_user",
                    type=anomaly.type.value,
                    summary=anomaly.summary,
                    merchant=anomaly.merchant,
                    category=anomaly.category.value if anomaly.category else None,
                    evidence=anomaly.evidence,
                    transactions=txns,
                    currency=currency,
                ),
            },
        ]
        result = await self._llm.generate_structured(
            messages=messages,  # type: ignore[arg-type]
            schema=AnomalyExplanation,
            temperature=self._settings.coach_temperature,
        )
        anomaly.explanation = result.explanation.strip()[:800]
        anomaly.suggested_action = result.suggested_action.strip()[:300]
        self._repo.add(anomaly)
