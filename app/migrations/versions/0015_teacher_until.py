"""Teacher roles that end: when a role granted from a request ends.

Compatible with 1.6.x instances during a rolling upgrade: the new column is
nullable and they ignore it.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("teacher_until", sa.DateTime(), nullable=True))
        batch.create_index("ix_users_teacher_until", ["teacher_until"])


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_teacher_until")
        batch.drop_column("teacher_until")
