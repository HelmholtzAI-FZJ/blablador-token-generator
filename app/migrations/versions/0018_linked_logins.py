"""Linked logins: further identity-provider subjects of one account.

Compatible with 1.9.x instances during a rolling upgrade: they ignore the
new table (a linked login signing in there gets a separate account, as
before).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "linked_logins",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("subject", name="uq_linked_logins_subject"),
    )
    op.create_index("ix_linked_logins_user_id", "linked_logins", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_linked_logins_user_id", table_name="linked_logins")
    op.drop_table("linked_logins")
