"""Bind reviewed generation images to the selected effect.

Revision ID: 8c1d2e3f4a5b
Revises: 7b0f3c4d5e6a
"""

import sqlalchemy as sa
from alembic import op

revision = "8c1d2e3f4a5b"
down_revision = "7b0f3c4d5e6a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_upload", sa.Column("effect_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_app_upload_effect",
        "app_upload",
        "app_effect",
        ["effect_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_app_upload_effect_id", "app_upload", ["effect_id"])


def downgrade() -> None:
    op.drop_index("ix_app_upload_effect_id", "app_upload")
    op.drop_constraint("fk_app_upload_effect", "app_upload", type_="foreignkey")
    op.drop_column("app_upload", "effect_id")
