"""Tests for the centralized/unhandled-exception error path.

Ensures that an unexpected, un-anticipated bug in the service layer never
leaks a stack trace or internal detail to the client — it must still come
back as a generic 500, while the real error is logged server-side (see
app/api/error_handlers.py and app/api/middleware.py).
"""

from fastapi.testclient import TestClient

from app.api.deps import get_url_service


class _ExplodingService:
    def resolve(self, code: str) -> str:
        raise RuntimeError("boom: unexpected bug, not a domain error")

    def get_metadata(self, code: str):
        raise RuntimeError("boom: unexpected bug, not a domain error")

    def create_short_url(self, **kwargs):
        raise RuntimeError("boom: unexpected bug, not a domain error")


def test_unhandled_exception_returns_generic_500_without_leaking_details(app):
    app.dependency_overrides[get_url_service] = lambda: _ExplodingService()
    # A generic (non-HTTPException) error is only ever handled by
    # Starlette's outermost ServerErrorMiddleware. TestClient's default
    # raise_server_exceptions=True re-raises such errors into the test
    # process (useful for catching bugs elsewhere); here we explicitly
    # disable that to assert on the actual HTTP response our handler
    # produces, since that's the client-visible behavior under test.
    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.get("/some-code")

    assert response.status_code == 500
    body = response.json()
    assert body == {"detail": "An unexpected error occurred"}
    assert "RuntimeError" not in response.text
    assert "boom" not in response.text
