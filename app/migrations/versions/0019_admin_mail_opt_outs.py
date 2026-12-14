"""Administrator mail preferences: the kinds of mail an admin opted out of.

Compatible with 1.9.x instances during a rolling upgrade: they ignore the
new table and keep mailing every administrator.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_mail_opt_outs",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("category", sa.String(40), primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("admin_mail_opt_outs")
