"""Courses get a description (required for new courses) and an optional URL.

Compatible with 1.7.x instances during a rolling upgrade: both columns are
nullable and they ignore them.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("courses") as batch:
        batch.add_column(sa.Column("description", sa.Text(), nullable=True))
        batch.add_column(sa.Column("url", sa.String(length=500), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("courses") as batch:
        batch.drop_column("url")
        batch.drop_column("description")
