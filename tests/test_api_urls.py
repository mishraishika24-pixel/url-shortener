"""API-level tests for URL creation and metadata endpoints.

These exercise the full stack (HTTP -> routes -> service -> repository ->
DB) through TestClient, verifying the public contract: status codes,
response shapes, and validation behavior a real client would depend on.
"""


def test_create_short_url_happy_path(client):
    response = client.post("/api/v1/urls", json={"url": "https://example.com/some/long/path"})

    assert response.status_code == 201
    body = response.json()
    assert len(body["code"]) == 7
    assert body["short_url"].endswith(body["code"])
    assert body["original_url"] == "https://example.com/some/long/path"
    assert body["is_custom_alias"] is False
    assert body["expires_at"] is None


def test_create_short_url_with_custom_alias(client):
    response = client.post(
        "/api/v1/urls", json={"url": "https://example.com/page", "custom_alias": "my-page"}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "my-page"
    assert body["is_custom_alias"] is True


def test_create_short_url_duplicate_alias_returns_409(client):
    client.post("/api/v1/urls", json={"url": "https://example.com/1", "custom_alias": "taken"})

    response = client.post(
        "/api/v1/urls", json={"url": "https://example.com/2", "custom_alias": "taken"}
    )

    assert response.status_code == 409
    assert "taken" in response.json()["detail"]


def test_create_short_url_invalid_url_returns_422(client):
    response = client.post("/api/v1/urls", json={"url": "not-a-valid-url"})

    assert response.status_code == 422


def test_create_short_url_reserved_alias_returns_422(client):
    response = client.post(
        "/api/v1/urls", json={"url": "https://example.com/x", "custom_alias": "health"}
    )

    assert response.status_code == 422


def test_create_short_url_invalid_alias_charset_returns_422(client):
    response = client.post(
        "/api/v1/urls", json={"url": "https://example.com/x", "custom_alias": "not valid!"}
    )

    assert response.status_code == 422


def test_get_metadata_happy_path(client):
    created = client.post("/api/v1/urls", json={"url": "https://example.com/meta"}).json()

    response = client.get(f"/api/v1/urls/{created['code']}")

    assert response.status_code == 200
    body = response.json()
    assert body["original_url"] == "https://example.com/meta"
    assert body["access_count"] == 0


def test_get_metadata_unknown_code_returns_404(client):
    response = client.get("/api/v1/urls/does-not-exist")

    assert response.status_code == 404
