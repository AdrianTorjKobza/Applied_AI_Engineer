"""Async database engine and session factory."""

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.domain import models  # noqa: F401  (registers tables on SQLModel.metadata)


def create_engine(database_url: str) -> AsyncEngine:
    """Create an async engine, making sure the SQLite parent directory exists."""
    if database_url.startswith("sqlite") and ":///" in database_url:
        db_path = database_url.split(":///", 1)[1]
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    return create_async_engine(database_url, connect_args={"timeout": 30})


async def init_db(engine: AsyncEngine) -> None:
    """Create tables if they do not exist (no migrations needed for this POC)."""
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Return a session factory producing SQLModel ``AsyncSession`` objects."""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
