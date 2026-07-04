"""Shared pytest fixtures.

An in-memory SQLite database is used for tests instead of PostgreSQL so the
suite runs fast and needs no external services, while still exercising the
real SQLAlchemy models/queries (only the DB engine differs from production).
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app)
