"""Remember the classes a student belonged to before the current one.

Revision ID: y20261224_cohort_history
Revises: x20261224_email_outbox
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "y20261224_cohort_history"
down_revision = "x20261224_email_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Starts empty: moves made before this revision were never recorded.
    op.create_table(
        "student_cohort_periods",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("student_id", sa.Integer, sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
        sa.Column("faculty_id", sa.Integer, sa.ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("semester", sa.Integer, nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date, nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("changed_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("end_date >= start_date", name="ck_student_cohort_period_dates"),
        sa.CheckConstraint("reason IN ('moved', 'promoted')", name="ck_student_cohort_period_reason"),
    )
    op.create_index("ix_student_cohort_periods_student", "student_cohort_periods", ["student_id", "start_date"])
    op.create_index("ix_student_cohort_periods_cohort", "student_cohort_periods", ["faculty_id", "semester", "end_date"])


def downgrade() -> None:
    op.drop_table("student_cohort_periods")
