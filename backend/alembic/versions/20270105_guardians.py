"""Guardians: a role that may only look, and which students each guardian sees.

Revision ID: l20270105_guardians
Revises: k20270104_fees
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "l20270105_guardians"
down_revision = "k20270104_fees"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new enum value can only be used once it is committed.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'guardian'")
    op.create_table(
        "guardian_links",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("guardian_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Integer, sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("relation", sa.String(16), nullable=False),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("guardian_id", "student_id", name="uq_guardian_link"),
        sa.CheckConstraint("relation IN ('father', 'mother', 'spouse', 'guardian', 'other')", name="ck_guardian_relation"),
    )
    op.create_index("ix_guardian_links_student", "guardian_links", ["student_id"])


def downgrade() -> None:
    # PostgreSQL can't drop an enum value; the accounts stay but can no longer sign in.
    op.drop_table("guardian_links")
    op.execute("UPDATE users SET is_active = false WHERE role::text = 'guardian'")
