"""Record user initiated account deletion requests.

Revision ID: 9d2e4f6a8b0c
Revises: 8c1d2e3f4a5b
"""

import sqlalchemy as sa
from alembic import op

revision = "9d2e4f6a8b0c"
down_revision = "8c1d2e3f4a5b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_account_deletion_request",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("app_user_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("retention_notice", sa.Text(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["app_user_id"], ["app_user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_app_account_deletion_request_app_user_id",
        "app_account_deletion_request",
        ["app_user_id"],
        unique=True,
    )
    op.create_index(
        "ix_app_account_deletion_request_status",
        "app_account_deletion_request",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_app_account_deletion_request_status",
        table_name="app_account_deletion_request",
    )
    op.drop_index(
        "ix_app_account_deletion_request_app_user_id",
        table_name="app_account_deletion_request",
    )
    op.drop_table("app_account_deletion_request")
