"""Leave requests, the attendance they excuse, and who may decide on them.

Revision ID: e20261229_leave
Revises: d20261228_exams
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "e20261229_leave"
down_revision = "d20261228_exams"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str) -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=True)


def upgrade() -> None:
    op.create_table(
        "leave_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("student_id", "students", "RESTRICT"),
        _ref("teacher_id", "teachers", "RESTRICT"),
        sa.Column("leave_type", sa.String(16), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        _ref("decided_by", "users", "SET NULL"),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.Text),
        _ref("cancelled_by", "users", "SET NULL"),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancellation_reason", sa.Text),
        sa.CheckConstraint("num_nonnulls(student_id, teacher_id) = 1", name="ck_leave_one_person"),
        sa.CheckConstraint("end_date >= start_date", name="ck_leave_date_order"),
        sa.CheckConstraint("leave_type IN ('sick', 'family', 'official', 'other')", name="ck_leave_type"),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'cancelled')", name="ck_leave_status"),
    )
    op.create_index("ix_leave_requests_student", "leave_requests", ["student_id", "start_date"])
    op.create_index("ix_leave_requests_teacher", "leave_requests", ["teacher_id", "start_date"])
    op.create_index("ix_leave_requests_status", "leave_requests", ["status", "start_date"])

    op.add_column("attendance_records", sa.Column("leave_request_id", sa.Integer, nullable=True))
    op.create_foreign_key("fk_attendance_leave_request", "attendance_records", "leave_requests",
                          ["leave_request_id"], ["id"], ondelete="RESTRICT")
    op.create_index("ix_attendance_leave_request", "attendance_records", ["leave_request_id"],
                    postgresql_where=sa.text("leave_request_id IS NOT NULL"))
    # Approving leave excuses absences, so it starts with whoever may already change attendance.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_leave')
        WHERE 'manage_attendance' = ANY(permissions) AND NOT 'manage_leave' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_leave')")
    op.drop_index("ix_attendance_leave_request", table_name="attendance_records")
    op.drop_constraint("fk_attendance_leave_request", "attendance_records", type_="foreignkey")
    op.drop_column("attendance_records", "leave_request_id")
    op.drop_table("leave_requests")
