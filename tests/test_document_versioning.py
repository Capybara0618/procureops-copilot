from __future__ import annotations

from sqlalchemy import select

from app.models.entities import Document, DocumentVersion


def _upload(client, headers, *, name: str, content: bytes) -> dict[str, object]:
    response = client.post(
        "/knowledge/upload",
        headers=headers,
        files={"file": (name, content, "text/markdown")},
        data={"allowed_roles": "employee", "tags": "version-test"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_document_versions_switch_atomically_and_keep_last_good_version(client, auth_headers, monkeypatch):
    headers = auth_headers("admin")
    first = _upload(
        client,
        headers,
        name="versioned-policy.md",
        content="# Policy\n\nThe approval threshold is CNY 100,000.".encode(),
    )
    second = _upload(
        client,
        headers,
        name="versioned-policy.md",
        content="# Policy\n\nThe approval threshold is CNY 200,000.".encode(),
    )

    assert first["source"]["version"] == 1
    assert second["duplicate"] is False

    session_factory = client.app.state.container.session_factory
    with session_factory() as db:
        document = db.scalar(select(Document).where(Document.title == "versioned-policy.md"))
        assert document is not None
        assert document.version == 2
        versions = list(
            db.scalars(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == document.id)
                .order_by(DocumentVersion.version)
            )
        )
        assert [(version.version, version.status) for version in versions] == [
            (1, "retired"),
            (2, "indexed"),
        ]

    def fail_parse(*args, **kwargs):
        raise ValueError("simulated parser failure")

    monkeypatch.setattr(client.app.state.container.ingestion_service.parser, "parse_bytes", fail_parse)
    failed = _upload(
        client,
        headers,
        name="versioned-policy.md",
        content="# Policy\n\nThis version must not become active.".encode(),
    )
    task = client.get(f"/knowledge/tasks/{failed['task_id']}", headers=headers)
    assert task.status_code == 200
    assert task.json()["status"] == "failed"

    with session_factory() as db:
        document = db.scalar(select(Document).where(Document.title == "versioned-policy.md"))
        assert document is not None
        assert document.version == 2
        assert document.status == "indexed"
        versions = list(
            db.scalars(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == document.id)
                .order_by(DocumentVersion.version)
            )
        )
        assert [(version.version, version.status) for version in versions] == [
            (1, "retired"),
            (2, "indexed"),
            (3, "failed"),
        ]
