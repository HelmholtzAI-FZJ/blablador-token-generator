"""Rate category set for an application, overriding its creators' category.

Compatible with 1.14.x instances during a rolling upgrade: a nullable column,
which they ignore.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.add_column(sa.Column("rate_category_id", sa.String(length=36), nullable=True))
        batch.create_index("ix_applications_rate_category_id", ["rate_category_id"])
        batch.create_foreign_key("fk_applications_rate_category_id", "rate_categories",
                                 ["rate_category_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.drop_constraint("fk_applications_rate_category_id", type_="foreignkey")
        batch.drop_index("ix_applications_rate_category_id")
        batch.drop_column("rate_category_id")
