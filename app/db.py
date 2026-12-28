"""SQLAlchemy database engine and session management."""
from __future__ import annotations

import os
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import PROJECT_ROOT, data_path


def database_url() -> str:
    configured = os.getenv("ONEBOX_DATABASE_URL", "").strip()
    if configured:
        return configured
    return f"sqlite:///{PROJECT_ROOT / 'data' / 'onebox_gtm.db'}"


engine = create_engine(
    database_url(),
    connect_args={"check_same_thread": False} if "sqlite" in database_url() else {},
    pool_pre_ping=True,
    future=True,
)

if "sqlite" in database_url():
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    data_path("data").mkdir(parents=True, exist_ok=True)
    from . import models  # noqa: F401
    from .services import bootstrap_state

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        bootstrap_state(db)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
