"""Engine creation, schema setup and sample data."""

from sqlalchemy import Engine, create_engine, func, insert, select

from app.db.tables import customers, metadata

SAMPLE_CUSTOMERS = [
    {"id": 1, "name": "Ada Lovelace", "email": "ada@example.com", "country": "UK", "tier": "gold"},
    {"id": 2, "name": "Lin Wei", "email": "lin.wei@example.com", "country": "China", "tier": "silver"},
    {"id": 3, "name": "Sam Okafor", "email": "sam.okafor@example.com", "country": "Nigeria", "tier": "gold"},
    {"id": 4, "name": "Maria Garcia", "email": "maria.garcia@example.com", "country": "Spain", "tier": "bronze"},
    {"id": 5, "name": "Omar Haddad", "email": "omar.haddad@example.com", "country": "UAE", "tier": "platinum"},
    {"id": 6, "name": "Priya Nair", "email": "priya.nair@example.com", "country": "India", "tier": "silver"},
    {"id": 7, "name": "Lukas Becker", "email": "lukas.becker@example.com", "country": "Germany", "tier": "gold"},
    {"id": 8, "name": "Aiko Tanaka", "email": "aiko.tanaka@example.com", "country": "Japan", "tier": "bronze"},
]


def build_engine(database_url: str) -> Engine:
    kwargs: dict = {"pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        # FastAPI runs sync routes in worker threads.
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15}
    else:
        kwargs["connect_args"] = {"connect_timeout": 10}
    return create_engine(database_url, **kwargs)


def init_db(engine: Engine) -> None:
    """Create tables and seed sample customers once."""
    metadata.create_all(engine)
    with engine.begin() as conn:
        if conn.execute(select(func.count()).select_from(customers)).scalar_one() == 0:
            conn.execute(insert(customers), SAMPLE_CUSTOMERS)
