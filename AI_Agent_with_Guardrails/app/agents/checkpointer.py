"""Durable LangGraph checkpoints: SQLite by default, PostgreSQL optional."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Checkpointer

from app.core.config import Settings


@contextmanager
def open_checkpointer(settings: Settings) -> Iterator[Checkpointer]:
    if settings.is_sqlite:
        conn = sqlite3.connect(settings.sqlite_checkpoint_path, check_same_thread=False)
        try:
            yield SqliteSaver(conn)
        finally:
            conn.close()
        return

    # Imported lazily: only needed with requirements-postgres.txt installed.
    from langgraph.checkpoint.postgres import PostgresSaver

    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()
        yield saver
