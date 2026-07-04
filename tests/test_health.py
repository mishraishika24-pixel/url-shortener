"""Tests for the liveness and readiness endpoints.

/health exists to guarantee it never accidentally grows a dependency (e.g.
a database call) that would make an orchestrator kill a healthy-but-slow
container. /ready exists to guarantee traffic is only routed here once the
database dependency is actually reachable.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.session import get_db


def test_health_returns_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_ready_when_db_reachable(client):
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_returns_503_when_db_unreachable(app, client):
    # A session bound to an unreachable SQLite path: connecting succeeds
    # lazily, but the actual query in the /ready handler fails, exercising
    # the same SQLAlchemyError path a real database outage would hit.
    broken_engine = create_engine("sqlite:////nonexistent-dir/does-not-exist.db")
    broken_session_local = sessionmaker(bind=broken_engine)

    def _broken_db():
        db = broken_session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _broken_db

    response = client.get("/ready")

    assert response.status_code == 503
