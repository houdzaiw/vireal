"""Archive legacy real-person intimacy effects without deleting task history.

Revision ID: 4d3e2f1a0b9c
Revises: e7f8a9b0c1d2
"""

from alembic import op
import sqlalchemy as sa

revision = "4d3e2f1a0b9c"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text(
            """UPDATE app_effect
               SET publish_status = 'archived', is_enabled = false,
                   updated_at = CURRENT_TIMESTAMP
               WHERE slug LIKE 'kiss-%' OR slug LIKE 'romance-%'"""
        )
    )
    connection.execute(
        sa.text(
            """UPDATE app_effect_category
               SET is_enabled = false, updated_at = CURRENT_TIMESTAMP
               WHERE slug IN ('kiss', 'romance')"""
        )
    )


def downgrade() -> None:
    # Historical tasks remain intact. Re-enabling retired products requires an
    # explicit future product review, not a database downgrade.
    pass
