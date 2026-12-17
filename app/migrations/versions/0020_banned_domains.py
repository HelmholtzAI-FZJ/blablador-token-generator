"""Banned email domains: their users are in the banned rate category.

Compatible with 1.10.x instances during a rolling upgrade: they ignore the
new table and keep reporting these users as external.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-17
"""
import uuid
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

DOMAINS = ["tp.edu.pl"]


def upgrade() -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    domains = op.create_table(
        "banned_domains",
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("domain"),
    )
    op.bulk_insert(domains, [{"domain": domain, "created_at": now} for domain in DOMAINS])
    # Until now an administrator could rename or delete the category.
    categories = sa.table("rate_categories", sa.column("id"), sa.column("name"), sa.column("description"),
                          sa.column("created_at", sa.DateTime()))
    connection = op.get_bind()
    if connection.scalar(sa.select(categories.c.id).where(categories.c.name == "banned")) is None:
        connection.execute(categories.insert().values(
            id=str(uuid.uuid4()), name="banned", description="No access", created_at=now))


def downgrade() -> None:
    op.drop_table("banned_domains")
