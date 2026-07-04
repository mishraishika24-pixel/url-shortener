"""Tests for the liveness endpoint.

Exists to guarantee /health never accidentally grows a dependency (e.g. a
database call) that would make an orchestrator kill a healthy-but-slow
container.
"""


def test_health_returns_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
