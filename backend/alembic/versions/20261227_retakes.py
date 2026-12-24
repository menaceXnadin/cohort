"""Subject retakes: a student sits a failed subject again with another class.

Revision ID: c20261227_retakes
Revises: b20261226_results
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "c20261227_retakes"
down_revision = "b20261226_results"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subject_retakes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("student_id", sa.Integer, sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("term_id", sa.Integer, sa.ForeignKey("semester_configurations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("faculty_id", sa.Integer, sa.ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("semester", sa.Integer, nullable=False),
        sa.Column("subject_id", sa.Integer, sa.ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("student_id", "term_id", "subject_id", name="uq_subject_retake"),
    )
    op.create_index("ix_subject_retakes_class", "subject_retakes", ["term_id", "faculty_id", "semester", "subject_id"])


def downgrade() -> None:
    op.drop_table("subject_retakes")
