from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.schema import CreateColumn

from .config import SETTINGS

engine = create_engine(
    SETTINGS.database_url,
    future=True,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False}
    if SETTINGS.database_url.startswith("sqlite")
    else {},
)
SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True
)
Base = declarative_base()


def init_db() -> None:
    from . import models

    Base.metadata.create_all(bind=engine)
    for model in (
        models.AzureCredential,
        models.Customer,
        models.UsageRecord,
        models.UsageAlertRecord,
    ):
        _ensure_table_columns(model)


def _ensure_table_columns(model: type) -> None:
    inspector = inspect(engine)
    table_name = model.__tablename__
    if not inspector.has_table(table_name):
        return

    current_columns = {column["name"] for column in inspector.get_columns(table_name)}
    missing_columns = [
        column
        for column in model.__table__.columns
        if column.name not in current_columns
    ]
    if not missing_columns:
        return

    preparer = engine.dialect.identifier_preparer
    quoted_table_name = preparer.quote(table_name)
    with engine.begin() as connection:
        for column in missing_columns:
            column_sql = str(CreateColumn(column).compile(dialect=engine.dialect)).strip()
            connection.execute(
                text(f"ALTER TABLE {quoted_table_name} ADD COLUMN {column_sql}")
            )


@contextmanager
def session_scope() -> Session:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

