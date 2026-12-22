"""Database schema (SQLAlchemy Core). Works on SQLite and PostgreSQL."""

from sqlalchemy import Column, Float, Integer, MetaData, String, Table, Text

metadata = MetaData()

customers = Table(
    "customers",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(100), nullable=False),
    Column("email", String(200), nullable=False),
    Column("country", String(60), nullable=False),
    Column("tier", String(20), nullable=False),
)

# Append-only, hash-chained audit trail.
audit_events = Table(
    "audit_events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("at", Float, nullable=False),
    Column("run_id", String(64), index=True),
    Column("user_id", String(80)),
    Column("event", String(60), nullable=False, index=True),
    Column("detail", Text, nullable=False),
    Column("policy_version", String(30), nullable=False),
    Column("prev_hash", String(64), nullable=False),
    Column("hash", String(64), nullable=False),
)

approvals = Table(
    "approvals",
    metadata,
    Column("action_id", String(64), primary_key=True),
    Column("run_id", String(64), nullable=False, index=True),
    Column("tool", String(40), nullable=False),
    Column("arguments", Text, nullable=False),  # JSON
    Column("reason", Text, nullable=False),
    Column("requested_by", String(80), nullable=False),
    Column("status", String(20), nullable=False, index=True),  # pending/approved/rejected/expired
    Column("created_at", Float, nullable=False),
    Column("expires_at", Float, nullable=False),
    Column("decided_by", String(80)),
    Column("decided_at", Float),
)

# Idempotency ledger: one row per executed side effect.
executions = Table(
    "executions",
    metadata,
    Column("idempotency_key", String(120), primary_key=True),
    Column("tool", String(40), nullable=False),
    Column("result", Text, nullable=False),  # JSON
    Column("at", Float, nullable=False),
)
