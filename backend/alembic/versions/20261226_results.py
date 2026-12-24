"""Results: a sheet per class, subject and term, marks per student, and who may manage them.

Revision ID: b20261226_results
Revises: a20261225_timetable_term
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision = "b20261226_results"
down_revision = "a20261225_timetable_term"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    now = sa.text("now()")
    op.create_table(
        "result_sheets",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("term_id", "semester_configurations", "RESTRICT"),
        _ref("faculty_id", "faculties", "RESTRICT"),
        sa.Column("semester", sa.Integer, nullable=False),
        _ref("subject_id", "subjects", "RESTRICT"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("note", sa.Text),
        sa.Column("rules", JSONB),
        sa.Column("credits", sa.Integer),
        _ref("submitted_by", "users", "SET NULL", True),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        _ref("published_by", "users", "SET NULL", True),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.UniqueConstraint("term_id", "faculty_id", "semester", "subject_id", name="uq_result_sheet_class"),
        sa.CheckConstraint("status IN ('draft', 'submitted', 'published')", name="ck_result_sheet_status"),
        sa.CheckConstraint("status <> 'published' OR (rules IS NOT NULL AND credits IS NOT NULL)",
                           name="ck_result_sheet_published"),
    )
    op.create_index("ix_result_sheets_subject", "result_sheets", ["subject_id"])
    op.create_table(
        "student_results",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("sheet_id", "result_sheets", "RESTRICT"),
        _ref("student_id", "students", "RESTRICT"),
        sa.Column("internal_marks", sa.Numeric(6, 2)),
        sa.Column("final_marks", sa.Numeric(6, 2)),
        sa.Column("final_absent", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("percentage", sa.Numeric(5, 2)),
        sa.Column("letter", sa.String(4)),
        sa.Column("grade_points", sa.Numeric(4, 2)),
        sa.Column("passed", sa.Boolean),
        _ref("updated_by", "users", "SET NULL", True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.UniqueConstraint("sheet_id", "student_id", name="uq_student_result"),
        sa.CheckConstraint("internal_marks >= 0 AND final_marks >= 0", name="ck_student_result_marks"),
        sa.CheckConstraint("NOT (final_absent AND final_marks IS NOT NULL)", name="ck_student_result_absent"),
    )
    op.create_index("ix_student_results_student", "student_results", ["student_id"])
    # Whoever runs the academic side can run results; others get it from an administrator manager.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_results')
        WHERE 'manage_academics' = ANY(permissions) AND NOT 'manage_results' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_results')")
    op.drop_table("student_results")
    op.drop_table("result_sheets")
