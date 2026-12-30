"""Banned domains may also be regular expressions.

Compatible with 1.15.x instances during a rolling upgrade: they ignore the
new column and treat every entry as a literal domain, so patterns match no
one until the upgrade is complete.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("banned_domains") as batch:
        batch.add_column(sa.Column("is_pattern", sa.Boolean(), nullable=False,
                                   server_default=sa.text("false")))


def downgrade() -> None:
    with op.batch_alter_table("banned_domains") as batch:
        batch.drop_column("is_pattern")
