"""Tests for the liveness and readiness endpoints.

/health exists to guarantee it never accidentally grows a dependency (e.g.
a database call) that would make an orchestrator kill a healthy-but-slow
container. /ready exists to guarantee traffic is only routed here once the
database dependency is actually reachable.
"""


def test_health_returns_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_ready_when_db_reachable(client):
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
