"""Gateway, repositories, rate limiter."""

import time

import pytest
from sqlalchemy import update

from app.core.errors import RateLimitExceededError, ToolExecutionError
from app.db.database import build_engine, init_db
from app.db.repositories import ApprovalRepository, AuditRepository, CustomerRepository, ExecutionLedger
from app.db.tables import audit_events
from app.schemas.agent import ToolProposal
from app.schemas.api import ApprovalView
from app.services.rate_limiter import RateLimiter
from app.tools.gateway import ToolGateway, build_default_gateway


@pytest.fixture
def engine(tmp_path):
    e = build_engine(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    init_db(e)
    yield e
    e.dispose()


@pytest.fixture
def gateway(engine, tmp_path):
    g = build_default_gateway(str(tmp_path / "ws"), str(tmp_path / "outbox"), CustomerRepository(engine), ExecutionLedger(engine), 5)
    (tmp_path / "ws").mkdir(exist_ok=True)
    yield g
    g.close()


def test_gateway_has_no_destructive_tool(gateway):
    with pytest.raises(ToolExecutionError, match="Unsupported"):
        gateway.execute(ToolProposal(tool="delete_database"), "k1")


def test_gateway_rechecks_path(gateway):
    with pytest.raises(ToolExecutionError):
        gateway.execute(ToolProposal(tool="file_read", args={"path": "../x.txt"}), "k2")


def test_sql_tool_reads_seeded_customers(gateway):
    result = gateway.execute(ToolProposal(tool="sql_read", args={"limit": 3}), "k3")
    assert result["count"] == 3 and result["rows"][0]["id"] == 8


def test_idempotent_replay_does_not_repeat_side_effect(gateway, tmp_path):
    p = ToolProposal(tool="email_send", args={"to": "a@example.com", "subject": "s", "body": "b"})
    first = gateway.execute(p, "run:1")
    second = gateway.execute(p, "run:1")
    assert first == second
    assert len(list((tmp_path / "outbox").glob("*.json"))) == 1


def test_atomic_file_write(gateway, tmp_path):
    gateway.execute(ToolProposal(tool="file_write", args={"path": "a.txt", "content": "hi"}), "k4")
    assert (tmp_path / "ws" / "a.txt").read_text() == "hi"
    assert not list((tmp_path / "ws").glob(".tmp-*"))


def test_tool_timeout(engine):
    class Slow:
        def run(self, args):
            time.sleep(1)
            return {}

    g = ToolGateway({"sql_read": Slow()}, ExecutionLedger(engine), timeout_seconds=0.1)
    with pytest.raises(ToolExecutionError, match="timed out"):
        g.execute(ToolProposal(tool="sql_read", args={"limit": 1}), "slow")
    g.close()


def test_audit_chain_detects_tampering(engine):
    audit = AuditRepository(engine)
    for i in range(3):
        audit.record("test", f"event {i}")
    assert audit.verify_chain().valid
    with engine.begin() as conn:
        conn.execute(update(audit_events).where(audit_events.c.id == 2).values(detail="edited"))
    result = audit.verify_chain()
    assert not result.valid and result.first_broken_id == 2


def test_approval_decision_is_atomic(engine):
    repo = ApprovalRepository(engine)
    repo.create(ApprovalView(action_id="a1", run_id="r1", tool="file_write", arguments={}, reason="x", requested_by="u", expires_at=time.time() + 60))
    assert repo.decide("a1", "approved", "boss") is True
    assert repo.decide("a1", "rejected", "other") is False
    assert repo.list_pending() == []


def test_rate_limiter_window():
    now = [0.0]
    limiter = RateLimiter(2, clock=lambda: now[0])
    limiter.check("u")
    limiter.check("u")
    with pytest.raises(RateLimitExceededError):
        limiter.check("u")
    limiter.check("other")  # limits are per user
    now[0] = 61
    limiter.check("u")
