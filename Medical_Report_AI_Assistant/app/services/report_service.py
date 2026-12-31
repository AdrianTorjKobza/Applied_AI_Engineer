"""Application service orchestrating parsing, the LangGraph workflow and persistence."""

import asyncio
import hashlib
import logging
import time
from typing import Any
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError, InvalidDocumentError, InvalidStateError, ReportNotFoundError
from app.db.models import AuditEvent, Report
from app.db.repository import ReportRepository
from app.schemas.report import ReportStatus, ReviewDecision
from app.services.parsing import MIN_TEXT_CHARS, DocumentParser, normalize_text
from app.workflow.graph import WorkflowGraph

logger = logging.getLogger(__name__)


class ReportService:
    """Use-cases for the report lifecycle: create, process, review, retry."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        graph: WorkflowGraph,
        parser: DocumentParser,
    ) -> None:
        self._sessions = session_factory
        self._graph = graph
        self._parser = parser

    # ------------------------------------------------------------- creation
    async def create_from_upload(self, filename: str, content: bytes) -> Report:
        # PDF/DOCX parsing is CPU-bound; keep it off the event loop.
        text = await asyncio.to_thread(self._parser.parse, filename, content)
        return await self._create(filename, text)

    async def create_from_text(self, text: str, title: str) -> Report:
        normalized = normalize_text(text)
        if len(normalized) < MIN_TEXT_CHARS:
            raise InvalidDocumentError("The report text is too short to analyse.")
        return await self._create(title, normalized)

    async def _create(self, filename: str, text: str) -> Report:
        report = Report(
            id=uuid4().hex,
            thread_id=uuid4().hex,
            filename=filename,
            sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            status=ReportStatus.PROCESSING,
            raw_text=text,
            findings=[],
            unsupported_findings=[],
            critical_flags=[],
            warnings=[],
        )
        async with self._sessions() as session, session.begin():
            repo = ReportRepository(session)
            repo.add(report)
            await session.flush()
            repo.add_audit(report.id, "report_uploaded", detail={"chars": len(text)})
        logger.info("report_created", extra={"report_id": report.id, "chars": len(text)})
        return report

    # ------------------------------------------------------------- queries
    async def get_report(self, report_id: str) -> Report:
        async with self._sessions() as session:
            report = await ReportRepository(session).get(report_id)
        if report is None:
            raise ReportNotFoundError(f"Report '{report_id}' was not found.")
        return report

    async def get_audit_trail(self, report_id: str) -> list[AuditEvent]:
        await self.get_report(report_id)
        async with self._sessions() as session:
            return await ReportRepository(session).list_audit(report_id)

    # ------------------------------------------------------------- processing
    async def process_report(self, report_id: str) -> None:
        """Run the workflow until it pauses for review (intended as a background task)."""
        report = await self.get_report(report_id)
        initial: dict[str, Any] = {"report_id": report.id, "raw_text": report.raw_text, "errors": []}
        await self._run_graph(report, initial, completed_event="processing_completed")

    async def retry_failed(self, report_id: str) -> Report:
        """Restart a failed report on a fresh workflow thread."""
        report = await self.get_report(report_id)
        if report.status != ReportStatus.FAILED:
            raise InvalidStateError("Only failed reports can be retried.")
        async with self._sessions() as session, session.begin():
            repo = ReportRepository(session)
            updated = await repo.update(
                report_id, status=ReportStatus.PROCESSING, error=None, thread_id=uuid4().hex
            )
            repo.add_audit(report_id, "retry_requested")
        assert updated is not None
        return updated

    # ------------------------------------------------------------- review
    async def begin_review(self, report_id: str, review: ReviewDecision) -> None:
        """Validate that a review is allowed and record it in the audit trail."""
        report = await self.get_report(report_id)
        if report.status != ReportStatus.AWAITING_REVIEW:
            raise InvalidStateError(
                f"Report is '{report.status}'. Reviews are only accepted while awaiting review."
            )
        async with self._sessions() as session, session.begin():
            repo = ReportRepository(session)
            if review.decision == "regenerate":
                await repo.update(report_id, status=ReportStatus.PROCESSING)
            repo.add_audit(report_id, f"review_{review.decision}", actor=review.reviewer)

    async def apply_review(self, report_id: str, review: ReviewDecision) -> None:
        """Resume the paused workflow with the clinician's decision."""
        report = await self.get_report(report_id)
        event = "regeneration_completed" if review.decision == "regenerate" else "report_finalized"
        await self._run_graph(
            report, Command(resume=review.model_dump()), completed_event=event, actor=review.reviewer
        )

    # ------------------------------------------------------------- internals
    async def _run_graph(
        self, report: Report, graph_input: Any, completed_event: str, actor: str = "system"
    ) -> None:
        config: RunnableConfig = {"configurable": {"thread_id": report.thread_id}}
        started = time.perf_counter()
        try:
            await self._graph.ainvoke(graph_input, config)
        except AppError as exc:
            logger.warning("report_processing_failed", extra={"report_id": report.id, "code": exc.code})
            await self._mark_failed(report.id, exc.message, exc.code)
            return
        except Exception:
            # Background-task boundary: without this catch-all the report would be
            # stuck in "processing" forever. Details go to logs, not to the client.
            logger.exception("report_processing_crashed", extra={"report_id": report.id})
            await self._mark_failed(
                report.id, "Unexpected error while processing the report.", "internal_error"
            )
            return
        await self._sync_from_graph(report.id, config, completed_event, actor, time.perf_counter() - started)

    async def _sync_from_graph(
        self, report_id: str, config: RunnableConfig, event: str, actor: str, duration_s: float
    ) -> None:
        snapshot = await self._graph.aget_state(config)
        values: dict[str, Any] = snapshot.values
        status = ReportStatus.AWAITING_REVIEW if snapshot.next else ReportStatus.FINALIZED
        fields: dict[str, Any] = {
            "status": status,
            "report_type": values.get("report_type"),
            "findings": values.get("findings", []),
            "unsupported_findings": values.get("unsupported_findings", []),
            "critical_flags": values.get("critical_flags", []),
            "summary": values.get("summary"),
            "draft_note": values.get("draft_note_markdown"),
            "warnings": sorted(set(values.get("errors", []))),
            "error": None,
        }
        if status == ReportStatus.FINALIZED:
            fields["final_note"] = values.get("final_note")
            fields["reviewer"] = values.get("reviewer")
        async with self._sessions() as session, session.begin():
            repo = ReportRepository(session)
            await repo.update(report_id, **fields)
            repo.add_audit(
                report_id,
                event,
                actor=actor,
                detail={
                    "status": str(status),
                    "findings": len(fields["findings"]),
                    "unsupported_findings": len(fields["unsupported_findings"]),
                    "critical_flags": len(fields["critical_flags"]),
                    "duration_s": round(duration_s, 2),
                },
            )
        logger.info(
            event, extra={"report_id": report_id, "status": str(status), "duration_s": round(duration_s, 2)}
        )

    async def _mark_failed(self, report_id: str, message: str, code: str) -> None:
        async with self._sessions() as session, session.begin():
            repo = ReportRepository(session)
            await repo.update(report_id, status=ReportStatus.FAILED, error=message)
            repo.add_audit(report_id, "processing_failed", detail={"code": code})
