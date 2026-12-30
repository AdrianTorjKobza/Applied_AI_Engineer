"""SQLite run history."""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from eval_harness.schemas import GateDecision, RunReport

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id       TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    git_sha      TEXT NOT NULL,
    prompt_hash  TEXT NOT NULL,
    pass_rate    REAL NOT NULL,
    mean_score   REAL NOT NULL,
    gate_passed  INTEGER NOT NULL,
    report_json  TEXT NOT NULL,
    gate_json    TEXT NOT NULL
)
"""


class RunSummary(BaseModel):
    run_id: str
    created_at: datetime
    git_sha: str
    prompt_hash: str
    pass_rate: float
    mean_score: float
    gate_passed: bool


class RunStore:
    """Persists every run so trends can be inspected over time."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    def _connect(self) -> closing[sqlite3.Connection]:
        # closing() matters on Windows, where open handles keep the file locked.
        return closing(sqlite3.connect(self._path))

    def save(self, report: RunReport, gate: GateDecision) -> None:
        with self._connect() as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report.run_id,
                    report.created_at.isoformat(),
                    report.manifest.git_sha,
                    report.manifest.prompt_hash,
                    report.pass_rate,
                    report.mean_score,
                    int(gate.passed),
                    report.model_dump_json(),
                    gate.model_dump_json(),
                ),
            )

    def recent(self, limit: int = 20) -> list[RunSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT run_id, created_at, git_sha, prompt_hash, pass_rate, mean_score, "
                "gate_passed FROM runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        keys = list(RunSummary.model_fields)
        return [RunSummary.model_validate(dict(zip(keys, row, strict=True))) for row in rows]

    def get(self, run_id: str) -> tuple[RunReport, GateDecision] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT report_json, gate_json FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        return RunReport.model_validate_json(row[0]), GateDecision.model_validate_json(row[1])
