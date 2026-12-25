"""Assignments, what students hand in, and their marks.

Revision ID: j20270103_assignments
Revises: i20270102_student_photos
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "j20270103_assignments"
down_revision = "i20270102_student_photos"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str = "RESTRICT") -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=ondelete == "SET NULL")


def _time(name: str, **kw) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, **kw)


def upgrade() -> None:
    op.create_table(
        "assignments",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("term_id", "semester_configurations"),
        _ref("faculty_id", "faculties"),
        sa.Column("semester", sa.Integer, nullable=False),
        _ref("subject_id", "subjects"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("instructions", sa.Text),
        _time("due_at"),
        sa.Column("allow_late", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("max_marks", sa.Numeric(6, 2)),
        sa.Column("file_name", sa.String(255)),
        sa.Column("stored_name", sa.String(64)),
        sa.Column("size_bytes", sa.BigInteger),
        _ref("created_by", "users", "SET NULL"),
        _time("created_at", server_default=sa.text("now()")),
        _time("updated_at", server_default=sa.text("now()")),
        sa.CheckConstraint("max_marks > 0", name="ck_assignment_max_marks"),
        sa.CheckConstraint("num_nonnulls(file_name, stored_name, size_bytes) IN (0, 3)", name="ck_assignment_file"),
    )
    op.create_index("ix_assignments_class", "assignments", ["term_id", "faculty_id", "semester", "subject_id"])
    op.create_index("ix_assignments_subject", "assignments", ["subject_id"])
    op.create_table(
        "assignment_submissions",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("assignment_id", "assignments"),
        _ref("student_id", "students"),
        sa.Column("text", sa.Text),
        _time("submitted_at"),
        sa.UniqueConstraint("assignment_id", "student_id", name="uq_assignment_submission"),
    )
    op.create_index("ix_assignment_submissions_student", "assignment_submissions", ["student_id"])
    op.create_table(
        "assignment_submission_files",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("submission_id", "assignment_submissions", "CASCADE"),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("stored_name", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
    )
    op.create_index("ix_assignment_submission_files_submission", "assignment_submission_files", ["submission_id"])
    op.create_table(
        "assignment_marks",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("assignment_id", "assignments"),
        _ref("student_id", "students"),
        sa.Column("marks", sa.Numeric(6, 2)),
        sa.Column("feedback", sa.Text),
        _ref("marked_by", "users", "SET NULL"),
        _time("marked_at"),
        sa.CheckConstraint("marks >= 0", name="ck_assignment_marks"),
        sa.UniqueConstraint("assignment_id", "student_id", name="uq_assignment_mark"),
    )
    op.create_index("ix_assignment_marks_student", "assignment_marks", ["student_id"])


def downgrade() -> None:
    for table in ("assignment_marks", "assignment_submission_files", "assignment_submissions", "assignments"):
        op.drop_table(table)
