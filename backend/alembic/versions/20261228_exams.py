"""Exams: rooms, the timetable, seats and who may sit, and who may manage them.

Revision ID: d20261228_exams
Revises: c20261227_retakes
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "d20261228_exams"
down_revision = "c20261227_retakes"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    now = sa.text("now()")
    op.create_table(
        "exam_rooms",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("capacity", sa.Integer, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.CheckConstraint("capacity > 0", name="ck_exam_room_capacity"),
    )
    op.create_index("uq_exam_room_name", "exam_rooms", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "exams",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("term_id", "semester_configurations", "RESTRICT"),
        _ref("faculty_id", "faculties", "RESTRICT"),
        sa.Column("semester", sa.Integer, nullable=False),
        _ref("subject_id", "subjects", "RESTRICT"),
        sa.Column("exam_date", sa.Date, nullable=False),
        sa.Column("start_time", sa.Time, nullable=False),
        sa.Column("end_time", sa.Time, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        _ref("created_by", "users", "SET NULL", True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.UniqueConstraint("term_id", "faculty_id", "semester", "subject_id", name="uq_exam_class"),
        sa.CheckConstraint("end_time > start_time", name="ck_exam_time_order"),
        sa.CheckConstraint("status IN ('draft', 'published')", name="ck_exam_status"),
    )
    op.create_index("ix_exams_date", "exams", ["exam_date"])
    op.create_index("ix_exams_subject", "exams", ["subject_id"])
    op.create_table(
        "exam_room_bookings",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("exam_id", "exams", "CASCADE"),
        _ref("room_id", "exam_rooms", "RESTRICT"),
        _ref("invigilator_id", "teachers", "RESTRICT", True),
        sa.UniqueConstraint("exam_id", "room_id", name="uq_exam_room_booking"),
    )
    op.create_index("ix_exam_room_bookings_room", "exam_room_bookings", ["room_id"])
    op.create_index("ix_exam_room_bookings_invigilator", "exam_room_bookings", ["invigilator_id"])
    op.create_table(
        "exam_seats",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("exam_id", "exams", "CASCADE"),
        _ref("student_id", "students", "RESTRICT"),
        _ref("room_id", "exam_rooms", "RESTRICT"),
        sa.Column("seat_no", sa.Integer, nullable=False),
        sa.UniqueConstraint("exam_id", "student_id", name="uq_exam_seat_student"),
        sa.UniqueConstraint("exam_id", "room_id", "seat_no", name="uq_exam_seat"),
        sa.CheckConstraint("seat_no > 0", name="ck_exam_seat_no"),
    )
    op.create_index("ix_exam_seats_student", "exam_seats", ["student_id"])
    op.create_index("ix_exam_seats_room", "exam_seats", ["room_id"])
    op.create_table(
        "exam_decisions",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("exam_id", "exams", "CASCADE"),
        _ref("student_id", "students", "RESTRICT"),
        sa.Column("allowed", sa.Boolean, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        _ref("decided_by", "users", "SET NULL", True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.UniqueConstraint("exam_id", "student_id", name="uq_exam_decision"),
    )
    op.create_index("ix_exam_decisions_student", "exam_decisions", ["student_id"])
    # Whoever runs the academic side can run exams; others get it from an administrator manager.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_exams')
        WHERE 'manage_academics' = ANY(permissions) AND NOT 'manage_exams' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_exams')")
    for table in ("exam_decisions", "exam_seats", "exam_room_bookings", "exams", "exam_rooms"):
        op.drop_table(table)
