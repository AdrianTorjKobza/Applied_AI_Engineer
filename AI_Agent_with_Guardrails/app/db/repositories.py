"""Repositories: the only code that talks SQL to the application database."""

import hashlib
import json
import threading
import time
from typing import Any

from sqlalchemy import Engine, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.db.tables import approvals, audit_events, customers, executions
from app.policies.tool_policies import POLICY_VERSION
from app.schemas.api import ApprovalView, AuditEventView, AuditVerification

GENESIS_HASH = "0" * 64


def _event_hash(prev_hash: str, row: dict[str, Any]) -> str:
    payload = json.dumps(
        {k: row[k] for k in ("at", "run_id", "user_id", "event", "detail", "policy_version")},
        sort_keys=True,
    )
    return hashlib.sha256((prev_hash + payload).encode("utf-8")).hexdigest()


class AuditRepository:
    """Append-only audit log. Each row stores the hash of the previous row,
    so editing or deleting history breaks the chain (tamper-evident, not tamper-proof).
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._lock = threading.Lock()  # keeps the chain linear within one process

    def record(self, event: str, detail: str, run_id: str | None = None, user_id: str | None = None) -> None:
        row = {
            "at": time.time(),
            "run_id": run_id,
            "user_id": user_id,
            "event": event,
            "detail": detail[:1000],
            "policy_version": POLICY_VERSION,
        }
        with self._lock, self._engine.begin() as conn:
            last = conn.execute(select(audit_events.c.hash).order_by(audit_events.c.id.desc()).limit(1)).scalar()
            row["prev_hash"] = last or GENESIS_HASH
            row["hash"] = _event_hash(row["prev_hash"], row)
            conn.execute(insert(audit_events).values(**row))

    def recent(self, limit: int = 100, run_id: str | None = None) -> list[AuditEventView]:
        query = select(audit_events).order_by(audit_events.c.id.desc()).limit(limit)
        if run_id:
            query = query.where(audit_events.c.run_id == run_id)
        with self._engine.connect() as conn:
            return [AuditEventView(**r._mapping) for r in conn.execute(query)]

    def verify_chain(self) -> AuditVerification:
        prev = GENESIS_HASH
        checked = 0
        with self._engine.connect() as conn:
            for r in conn.execute(select(audit_events).order_by(audit_events.c.id)):
                row = dict(r._mapping)
                if row["prev_hash"] != prev or _event_hash(prev, row) != row["hash"]:
                    return AuditVerification(valid=False, checked=checked, first_broken_id=row["id"])
                prev = row["hash"]
                checked += 1
        return AuditVerification(valid=True, checked=checked)

    def counts_by_event(self) -> dict[str, int]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(audit_events.c.event, func.count()).group_by(audit_events.c.event))
            return {event: count for event, count in rows}


class ApprovalRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(self, view: ApprovalView) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                insert(approvals).values(
                    action_id=view.action_id,
                    run_id=view.run_id,
                    tool=view.tool,
                    arguments=json.dumps(view.arguments),
                    reason=view.reason,
                    requested_by=view.requested_by,
                    status="pending",
                    created_at=time.time(),
                    expires_at=view.expires_at,
                )
            )

    def get(self, action_id: str) -> ApprovalView | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(approvals).where(approvals.c.action_id == action_id)).first()
        return self._to_view(row) if row else None

    def list_pending(self) -> list[ApprovalView]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(approvals).where(approvals.c.status == "pending").order_by(approvals.c.created_at)
            )
            return [self._to_view(r) for r in rows]

    def decide(self, action_id: str, status: str, decided_by: str) -> bool:
        """Atomically move a pending approval to a final status.

        Returns False if it was no longer pending (already decided by someone else).
        """
        with self._engine.begin() as conn:
            result = conn.execute(
                update(approvals)
                .where(approvals.c.action_id == action_id, approvals.c.status == "pending")
                .values(status=status, decided_by=decided_by, decided_at=time.time())
            )
            return result.rowcount == 1

    @staticmethod
    def _to_view(row) -> ApprovalView:
        m = row._mapping
        return ApprovalView(
            action_id=m["action_id"],
            run_id=m["run_id"],
            tool=m["tool"],
            arguments=json.loads(m["arguments"]),
            reason=m["reason"],
            requested_by=m["requested_by"],
            expires_at=m["expires_at"],
            status=m["status"],
        )


class ExecutionLedger:
    """Idempotency: a side effect with the same key never runs twice."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, key: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            value = conn.execute(select(executions.c.result).where(executions.c.idempotency_key == key)).scalar()
        return json.loads(value) if value is not None else None

    def save(self, key: str, tool: str, result: dict[str, Any]) -> None:
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    insert(executions).values(
                        idempotency_key=key, tool=tool, result=json.dumps(result, default=str), at=time.time()
                    )
                )
        except IntegrityError:
            pass  # Another worker recorded it first; the first result wins.


class CustomerRepository:
    """Fixed, parameterized, read-only queries. The LLM never writes SQL."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def latest(self, limit: int) -> list[dict[str, Any]]:
        query = select(customers).order_by(customers.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(query)]
