"""Shared pytest fixtures.

An in-memory SQLite database is used for tests instead of PostgreSQL so the
suite runs fast and needs no external services, while still exercising the
real SQLAlchemy models/queries (only the DB engine differs from production).
A single StaticPool connection is shared across the test so all sessions
see the same in-memory database.
"""

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

from app.database.session import get_db
from app.main import create_app
from app.models import Base


def _build_app_with_overridden_db(engine: Engine) -> FastAPI:
    application = create_app()
    session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    def _get_db_override() -> Generator[Session, None, None]:
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    application.dependency_overrides[get_db] = _get_db_override
    return application


@pytest.fixture
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db_session(db_engine) -> Generator[Session, None, None]:
    session_local = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, future=True)
    session = session_local()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def app(db_engine):
    return _build_app_with_overridden_db(db_engine)


@pytest.fixture
def client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def concurrent_client(tmp_path) -> Generator[TestClient, None, None]:
    """A client backed by a file-based SQLite database with a real
    connection pool (NullPool: a fresh connection per checkout).

    The default `client` fixture uses a single shared in-memory SQLite
    connection (StaticPool), which serializes all sessions onto one
    physical connection — fine for sequential tests, but it means two
    "concurrent" threads would actually corrupt each other's transactions
    rather than behaving like independent DB clients. This fixture exists
    specifically for true multi-connection concurrency tests.
    """
    db_path = tmp_path / "concurrency_test.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"timeout": 30, "check_same_thread": False},
        poolclass=NullPool,
    )
    Base.metadata.create_all(engine)
    application = _build_app_with_overridden_db(engine)
    with TestClient(application) as test_client:
        yield test_client
    engine.dispose()
