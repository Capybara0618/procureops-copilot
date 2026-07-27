def test_security_headers_and_request_correlation_are_present(client):
    response = client.get("/health", headers={"X-Request-ID": "interview-demo-123"})
    assert response.status_code == 200
    assert response.headers["x-request-id"] == "interview-demo-123"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"


def test_untrusted_request_id_characters_are_removed(client):
    response = client.get("/health", headers={"X-Request-ID": "safe<> id"})
    assert response.headers["x-request-id"] == "safeid"


def test_query_string_token_cannot_authenticate_event_stream(client):
    login = client.post("/auth/login", json={"username": "admin", "password": "admin"})
    token = login.json()["token"]

    response = client.get(f"/knowledge/tasks/missing/stream?token={token}")

    assert response.status_code == 401
