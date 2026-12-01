"""Key requests: an app asks for an API key, the user approves it in the
browser and the app collects the key (the key hand-off).

Compatible with 1.5.x instances during a rolling upgrade: the new table is
only used by this release.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "key_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("user_code", sa.String(length=8), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("return_url", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("last_polled_at", sa.DateTime(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("token_id", sa.String(length=36), nullable=True),
        sa.Column("sealed_token", sa.String(length=512), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_hash"),
        sa.UniqueConstraint("user_code"),
    )
    op.create_index("ix_key_requests_expires_at", "key_requests", ["expires_at"])
    op.create_index("ix_key_requests_user_id", "key_requests", ["user_id"])
    op.create_index("ix_key_requests_token_id", "key_requests", ["token_id"])


def downgrade() -> None:
    op.drop_index("ix_key_requests_token_id", table_name="key_requests")
    op.drop_index("ix_key_requests_user_id", table_name="key_requests")
    op.drop_index("ix_key_requests_expires_at", table_name="key_requests")
    op.drop_table("key_requests")
