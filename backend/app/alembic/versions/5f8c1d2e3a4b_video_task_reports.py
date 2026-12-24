"""Store owned video reports and review decisions.

Revision ID: 5f8c1d2e3a4b
Revises: 4d3e2f1a0b9c
"""

import sqlalchemy as sa
from alembic import op

revision = "5f8c1d2e3a4b"
down_revision = "4d3e2f1a0b9c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_video_task_report",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("video_task_id", sa.Uuid(), nullable=False),
        sa.Column("reporter_app_user_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=False),
        sa.Column("details", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("resolution_note", sa.String(length=500), nullable=True),
        sa.Column("reviewed_by_admin_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["video_task_id"], ["app_video_task.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["reporter_app_user_id"], ["app_user.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_admin_id"], ["user.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_app_video_task_report_video_task_id",
        "app_video_task_report",
        ["video_task_id"],
        unique=True,
    )
    op.create_index(
        "ix_app_video_task_report_reporter_app_user_id",
        "app_video_task_report",
        ["reporter_app_user_id"],
    )
    op.create_index(
        "ix_app_video_task_report_status", "app_video_task_report", ["status"]
    )


def downgrade() -> None:
    op.drop_table("app_video_task_report")
