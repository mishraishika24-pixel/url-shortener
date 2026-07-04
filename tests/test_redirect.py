"""Integration tests for the redirect endpoint.

These verify the redirect behavior end-to-end (create -> redirect ->
metadata), which is called out explicitly as a required integration test
in the spec, not just a unit test of the service in isolation. Also covers
the concurrency requirement: two simultaneous requests for the same custom
alias must result in exactly one winner.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from app.database.session import get_db
from app.models.short_url import ShortUrl


def test_redirect_returns_302_to_original_url(client):
    created = client.post("/api/v1/urls", json={"url": "https://example.com/redirect-me"}).json()

    response = client.get(f"/{created['code']}", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/redirect-me"


def test_redirect_increments_access_count(client):
    created = client.post("/api/v1/urls", json={"url": "https://example.com/counted"}).json()

    client.get(f"/{created['code']}", follow_redirects=False)
    client.get(f"/{created['code']}", follow_redirects=False)
    client.get(f"/{created['code']}", follow_redirects=False)

    metadata = client.get(f"/api/v1/urls/{created['code']}").json()
    assert metadata["access_count"] == 3


def test_redirect_unknown_code_returns_404(client):
    response = client.get("/no-such-code", follow_redirects=False)

    assert response.status_code == 404


def test_redirect_expired_code_returns_410(client):
    created = client.post(
        "/api/v1/urls",
        json={"url": "https://example.com/expiring", "expires_in_minutes": 1},
    ).json()

    # Directly backdate expiry in the DB rather than sleeping in the test.
    db_gen = client.app.dependency_overrides[get_db]()
    db = next(db_gen)
    short_url = db.query(ShortUrl).filter(ShortUrl.code == created["code"]).one()
    short_url.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()

    response = client.get(f"/{created['code']}", follow_redirects=False)

    assert response.status_code == 410


def test_concurrent_requests_for_same_alias_only_one_succeeds(concurrent_client):
    """Fires two creation requests for the same custom alias concurrently,
    each against its own real DB connection, and asserts the database's
    unique constraint (not application-level locking) is what arbitrates
    the race: exactly one 201, exactly one 409.
    """

    def create() -> int:
        response = concurrent_client.post(
            "/api/v1/urls",
            json={"url": "https://example.com/race", "custom_alias": "race-alias"},
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: create(), range(2)))

    assert sorted(results) == [201, 409]
