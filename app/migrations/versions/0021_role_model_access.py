"""Which models a role lets the API gateway show, and email domains whose
users hold a role.

Compatible with 1.11.x instances during a rolling upgrade: they ignore the
new columns and table, and the defaults restrict nothing.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("roles") as batch:
        batch.add_column(sa.Column("model_access", sa.String(length=8), server_default=sa.text("'all'"),
                                   nullable=False))
        batch.add_column(sa.Column("model_patterns", sa.Text(), server_default=sa.text("''"), nullable=False))
    op.create_table(
        "role_domains",
        sa.Column("role_id", sa.String(length=36), nullable=False),
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("role_id", "domain"),
    )


def downgrade() -> None:
    op.drop_table("role_domains")
    with op.batch_alter_table("roles") as batch:
        batch.drop_column("model_patterns")
        batch.drop_column("model_access")
