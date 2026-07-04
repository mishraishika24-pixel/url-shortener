"""Shared pytest fixtures.

An in-memory SQLite database is used for tests instead of PostgreSQL so the
suite runs fast and needs no external services, while still exercising the
real SQLAlchemy models/queries (only the DB engine differs from production).
A single StaticPool connection is shared across the test so all sessions
see the same in-memory database.
"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.session import get_db
from app.main import create_app
from app.models import Base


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
    application = create_app()
    session_local = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, future=True)

    def _get_db_override() -> Generator[Session, None, None]:
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    application.dependency_overrides[get_db] = _get_db_override
    return application


@pytest.fixture
def client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client
