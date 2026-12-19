"""Gate newly stored videos on a delivery review decision.

Revision ID: 6a9e4c2d1b7f
Revises: 5f8c1d2e3a4b
"""

import sqlalchemy as sa
from alembic import op

revision = "6a9e4c2d1b7f"
down_revision = "5f8c1d2e3a4b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "app_video_task",
        sa.Column(
            "delivery_review_status",
            sa.String(length=20),
            nullable=False,
            server_default="approved",
        ),
    )
    op.add_column(
        "app_video_task",
        sa.Column("delivery_reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "app_video_task",
        sa.Column("delivery_reviewed_by_admin_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "app_video_task",
        sa.Column("delivery_review_note", sa.String(length=500), nullable=True),
    )
    op.create_foreign_key(
        "fk_video_task_delivery_reviewer",
        "app_video_task",
        "user",
        ["delivery_reviewed_by_admin_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_app_video_task_delivery_review_status",
        "app_video_task",
        ["delivery_review_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_app_video_task_delivery_review_status", "app_video_task")
    op.drop_constraint(
        "fk_video_task_delivery_reviewer", "app_video_task", type_="foreignkey"
    )
    op.drop_column("app_video_task", "delivery_review_note")
    op.drop_column("app_video_task", "delivery_reviewed_by_admin_id")
    op.drop_column("app_video_task", "delivery_reviewed_at")
    op.drop_column("app_video_task", "delivery_review_status")
