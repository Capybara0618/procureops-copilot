from __future__ import annotations

from datetime import UTC, datetime, timedelta


def test_business_cannot_access_admin_knowledge_endpoints(client, auth_headers):
    business_headers = auth_headers("business")

    sources = client.get("/knowledge/sources", headers=business_headers)
    assert sources.status_code == 403

    delete_response = client.post(
        "/knowledge/delete",
        headers=business_headers,
        json={"document_ids": ["fake-id"]},
    )
    assert delete_response.status_code == 403


def test_role_based_project_visibility(client, auth_headers):
    business_headers = auth_headers("business")
    procurement_headers = auth_headers("procurement")
    legal_headers = auth_headers("legal")

    created = client.post(
        "/projects",
        headers=business_headers,
        json={
            "title": "权限可见性测试",
            "requester_name": "Alice",
            "department": "Ignored by business role",
            "vendor_name": "AlphaDesk",
            "category": "software",
            "budget_amount": 1000,
            "currency": "CNY",
            "summary": "test project",
            "data_scope": "none",
        },
    )
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]

    procurement_list = client.get("/projects", headers=procurement_headers)
    assert procurement_list.status_code == 200
    assert all(item["id"] != project_id for item in procurement_list.json())

    legal_list = client.get("/projects", headers=legal_headers)
    assert legal_list.status_code == 200
    assert all(item["id"] != project_id for item in legal_list.json())


def test_logout_invalidates_token(client, auth_headers):
    manager_headers = auth_headers("manager")

    me_before = client.get("/auth/me", headers=manager_headers)
    assert me_before.status_code == 200

    logout = client.post("/auth/logout", headers=manager_headers)
    assert logout.status_code == 200

    me_after = client.get("/auth/me", headers=manager_headers)
    assert me_after.status_code == 401


def test_admin_can_delete_knowledge_document(client, auth_headers):
    admin_headers = auth_headers("admin")
    upload = client.post(
        "/knowledge/upload",
        headers=admin_headers,
        files={
            "file": ("admin_delete_me.md", "# 删除测试\n\n这是一份待删除的知识文档。".encode("utf-8"), "text/markdown")
        },
        data={"allowed_roles": "employee,admin", "tags": "sample,manual"},
    )
    assert upload.status_code == 200, upload.text
    document_id = upload.json()["source"]["id"]

    delete_response = client.post(
        "/knowledge/delete",
        headers=admin_headers,
        json={"document_ids": [document_id]},
    )
    assert delete_response.status_code == 200, delete_response.text
    payload = delete_response.json()
    assert payload["deleted"] == 1
    assert payload["protected_titles"] == []

    sources = client.get("/knowledge/sources", headers=admin_headers)
    assert sources.status_code == 200
    assert all(item["id"] != document_id for item in sources.json())


def test_demo_passwords_use_salted_scrypt_hashes(client):
    container = client.app.state.container
    db = container.session_factory()
    try:
        admin = container.auth_service.repository.get_user_by_username(db, "admin")
        manager = container.auth_service.repository.get_user_by_username(db, "manager")
        assert admin is not None and admin.password_hash.startswith("scrypt$")
        assert manager is not None and manager.password_hash.startswith("scrypt$")
        assert admin.password_hash != manager.password_hash
    finally:
        db.close()


def test_expired_session_is_rejected_and_removed(client):
    login = client.post("/auth/login", json={"username": "manager", "password": "manager"})
    assert login.status_code == 200
    token = login.json()["token"]

    container = client.app.state.container
    db = container.session_factory()
    try:
        session = container.auth_service.repository.get_session(
            db,
            container.auth_service.session_token_digest(token),
        )
        assert session is not None
        session.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
        db.commit()
    finally:
        db.close()

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_session_token_is_not_stored_in_plaintext(client):
    login = client.post("/auth/login", json={"username": "manager", "password": "manager"})
    assert login.status_code == 200
    token = login.json()["token"]
    container = client.app.state.container
    db = container.session_factory()
    try:
        assert container.auth_service.repository.get_session(db, token) is None
        digest = container.auth_service.session_token_digest(token)
        assert digest != token
        assert container.auth_service.repository.get_session(db, digest) is not None
    finally:
        db.close()


def test_login_rate_limit_blocks_repeated_failures(client):
    for _ in range(5):
        response = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        assert response.status_code == 401

    blocked = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_demo_account_endpoint_can_be_disabled(client):
    auth_service = client.app.state.container.auth_service
    auth_service.demo_mode = False
    try:
        response = client.get("/auth/demo-accounts")
        assert response.status_code == 404
    finally:
        auth_service.demo_mode = True


def test_knowledge_upload_rejects_unsupported_files_and_private_urls(client, auth_headers):
    admin_headers = auth_headers("admin")
    unsupported = client.post(
        "/knowledge/upload",
        headers=admin_headers,
        files={"file": ("payload.exe", b"not-an-executable", "application/octet-stream")},
        data={"allowed_roles": "admin"},
    )
    assert unsupported.status_code == 400

    private_url = client.post(
        "/knowledge/upload",
        headers=admin_headers,
        data={"remote_url": "http://127.0.0.1/internal", "allowed_roles": "admin"},
    )
    assert private_url.status_code == 400
