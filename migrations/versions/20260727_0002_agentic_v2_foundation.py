"""Add document versions and optimistic project concurrency.

Revision ID: 20260727_0002
Revises: 20260713_0001
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from alembic import op
import sqlalchemy as sa


revision = "20260727_0002"
down_revision = "20260713_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=50), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("allowed_roles", sa.String(length=120), nullable=False),
        sa.Column("tags", sa.String(length=255), nullable=False),
        sa.Column("authority_level", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("effective_at", sa.DateTime(), nullable=False),
        sa.Column("retired_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "version", name="uq_document_versions_document_version"),
    )
    op.create_index("ix_document_versions_document_id", "document_versions", ["document_id"])
    op.create_index("ix_document_versions_sha256", "document_versions", ["sha256"])
    op.create_index("ix_document_versions_status", "document_versions", ["status"])
    op.create_index("ix_document_versions_authority_level", "document_versions", ["authority_level"])

    with op.batch_alter_table("procurement_projects") as batch:
        batch.add_column(sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    with op.batch_alter_table("chunks") as batch:
        batch.add_column(sa.Column("document_version_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_chunks_document_version_id",
            "document_versions",
            ["document_version_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_chunks_document_version_id", ["document_version_id"])
    with op.batch_alter_table("indexing_tasks") as batch:
        batch.add_column(sa.Column("document_version_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_indexing_tasks_document_version_id",
            "document_versions",
            ["document_version_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_indexing_tasks_document_version_id", ["document_version_id"])

    connection = op.get_bind()
    documents = connection.execute(
        sa.text(
            """
            SELECT id, version, source_type, source_path, sha256, allowed_roles, tags, status, created_at
            FROM documents
            """
        )
    ).mappings()
    now = datetime.now(UTC).replace(tzinfo=None)
    for document in documents:
        version_id = str(uuid.uuid4())
        connection.execute(
            sa.text(
                """
                INSERT INTO document_versions (
                    id, document_id, version, source_type, source_path, sha256, allowed_roles, tags,
                    authority_level, status, effective_at, retired_at, created_at
                ) VALUES (
                    :id, :document_id, :version, :source_type, :source_path, :sha256, :allowed_roles, :tags,
                    :authority_level, :status, :effective_at, NULL, :created_at
                )
                """
            ),
            {
                "id": version_id,
                "document_id": document["id"],
                "version": document["version"],
                "source_type": document["source_type"],
                "source_path": document["source_path"],
                "sha256": document["sha256"],
                "allowed_roles": document["allowed_roles"],
                "tags": document["tags"],
                "authority_level": "internal_policy",
                "status": document["status"],
                "effective_at": document["created_at"] or now,
                "created_at": document["created_at"] or now,
            },
        )
        connection.execute(
            sa.text("UPDATE chunks SET document_version_id = :version_id WHERE document_id = :document_id"),
            {"version_id": version_id, "document_id": document["id"]},
        )
        connection.execute(
            sa.text(
                """
                UPDATE indexing_tasks
                SET document_version_id = :version_id
                WHERE document_id = :document_id AND document_version_id IS NULL
                """
            ),
            {"version_id": version_id, "document_id": document["id"]},
        )


def downgrade() -> None:
    with op.batch_alter_table("indexing_tasks") as batch:
        batch.drop_index("ix_indexing_tasks_document_version_id")
        batch.drop_constraint("fk_indexing_tasks_document_version_id", type_="foreignkey")
        batch.drop_column("document_version_id")
    with op.batch_alter_table("chunks") as batch:
        batch.drop_index("ix_chunks_document_version_id")
        batch.drop_constraint("fk_chunks_document_version_id", type_="foreignkey")
        batch.drop_column("document_version_id")
    with op.batch_alter_table("procurement_projects") as batch:
        batch.drop_column("revision")
    op.drop_index("ix_document_versions_authority_level", table_name="document_versions")
    op.drop_index("ix_document_versions_status", table_name="document_versions")
    op.drop_index("ix_document_versions_sha256", table_name="document_versions")
    op.drop_index("ix_document_versions_document_id", table_name="document_versions")
    op.drop_table("document_versions")
