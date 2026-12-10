"""Rate categories for the API gateway, internal email domains, and the
category an administrator set for a user.

Compatible with 1.7.x instances during a rolling upgrade: new tables and a
nullable column, which they ignore.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-10
"""
import uuid
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

CATEGORIES = [
    ("external", "Everyone not on an internal domain (automatic)"),
    ("internal", "Users on an internal email domain (automatic)"),
    ("elevated", "Availability requirements, such as services in production"),
    ("punished", "Traffic pushed a model's latency out of control; much slower access"),
    ("banned", "No access"),
    ("superuser", "No limits; meant for the Blablador web frontend itself"),
]
DOMAINS = ["fz-juelich.de", "ptj.de", "helmholtz.de"]


def upgrade() -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    categories = op.create_table(
        "rate_categories",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    domains = op.create_table(
        "internal_domains",
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("domain"),
    )
    op.bulk_insert(categories, [
        {"id": str(uuid.uuid4()), "name": name, "description": description, "created_at": now}
        for name, description in CATEGORIES
    ])
    op.bulk_insert(domains, [{"domain": domain, "created_at": now} for domain in DOMAINS])
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("rate_category_id", sa.String(length=36), nullable=True))
        batch.create_index("ix_users_rate_category_id", ["rate_category_id"])
        batch.create_foreign_key("fk_users_rate_category_id", "rate_categories", ["rate_category_id"], ["id"],
                                 ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("fk_users_rate_category_id", type_="foreignkey")
        batch.drop_index("ix_users_rate_category_id")
        batch.drop_column("rate_category_id")
    op.drop_table("internal_domains")
    op.drop_table("rate_categories")
