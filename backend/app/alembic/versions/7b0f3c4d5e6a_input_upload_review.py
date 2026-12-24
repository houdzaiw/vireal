"""Require review of newly uploaded hosted images before generation.

Revision ID: 7b0f3c4d5e6a
Revises: 6a9e4c2d1b7f
"""

import sqlalchemy as sa
from alembic import op

revision = "7b0f3c4d5e6a"
down_revision = "6a9e4c2d1b7f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "app_upload",
        sa.Column(
            "rights_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "app_upload",
        sa.Column(
            "review_status",
            sa.String(length=20),
            nullable=False,
            server_default="approved",
        ),
    )
    op.add_column(
        "app_upload",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "app_upload",
        sa.Column("reviewed_by_admin_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "app_upload",
        sa.Column("review_note", sa.String(length=500), nullable=True),
    )
    op.create_foreign_key(
        "fk_app_upload_reviewer",
        "app_upload",
        "user",
        ["reviewed_by_admin_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_app_upload_review_status", "app_upload", ["review_status"])


def downgrade() -> None:
    op.drop_index("ix_app_upload_review_status", "app_upload")
    op.drop_constraint("fk_app_upload_reviewer", "app_upload", type_="foreignkey")
    op.drop_column("app_upload", "review_note")
    op.drop_column("app_upload", "reviewed_by_admin_id")
    op.drop_column("app_upload", "reviewed_at")
    op.drop_column("app_upload", "review_status")
    op.drop_column("app_upload", "rights_confirmed")
