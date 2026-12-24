"""Database engine, session factory and declarative base."""

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings

settings = get_settings()


class Base(DeclarativeBase):
    """Base class for all ORM models."""


def _build_engine():
    url = settings.database_url
    connect_args: dict = {}

    if url.startswith("sqlite"):
        # SQLite is only meant for quick local tests; allow use across threads.
        connect_args["check_same_thread"] = False

    created_engine = create_engine(
        url,
        pool_pre_ping=True,  # transparently reconnect if PostgreSQL dropped the connection
        connect_args=connect_args,
    )

    if url.startswith("sqlite"):
        # SQLite does not enforce foreign keys (ON DELETE CASCADE) unless asked to.
        @event.listens_for(created_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):  # pragma: no cover
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return created_engine


engine = _build_engine()

# expire_on_commit=False keeps ORM objects readable after commit (useful for responses).
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session():
    """Yield a database session and always close it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()