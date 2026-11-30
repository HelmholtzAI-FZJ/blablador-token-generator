"""Course quotas: requested by the teacher, approved by an admin.

Existing courses become approved without limits, so they keep working.
Compatible with 1.4.x instances during a rolling upgrade: every new column
is nullable or has a server default, and courses those instances create
count as approved, as they did before.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("courses") as batch:
        batch.add_column(sa.Column(
            "quota_status", sa.String(length=16), nullable=False, server_default=sa.text("'approved'")
        ))
        batch.add_column(sa.Column("requested_student_limit", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("requested_course_limit", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("quota_requested_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("student_limit", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("course_limit", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("rate_k", sa.Float(), nullable=True))
        batch.add_column(sa.Column("quota_reviewed_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("quota_reviewed_by_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("quota_review_note", sa.String(length=500), nullable=True))
        batch.create_foreign_key(
            "fk_courses_quota_reviewed_by_id", "users", ["quota_reviewed_by_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("courses") as batch:
        batch.drop_constraint("fk_courses_quota_reviewed_by_id", type_="foreignkey")
        for column in ("quota_review_note", "quota_reviewed_by_id", "quota_reviewed_at", "rate_k",
                       "course_limit", "student_limit", "quota_requested_at",
                       "requested_course_limit", "requested_student_limit", "quota_status"):
            batch.drop_column(column)
