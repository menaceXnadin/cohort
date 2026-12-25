"""Admissions: rounds, applications with documents, and a limit on public requests.

Revision ID: m20270106_admissions
Revises: l20270105_guardians
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "m20270106_admissions"
down_revision = "l20270105_guardians"
branch_labels = None
depends_on = None


def _ref(name: str, target: str, ondelete: str = "RESTRICT", nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete=ondelete), nullable=nullable or ondelete == "SET NULL")


def _time(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _text(name: str, longest: int) -> sa.Column:
    return sa.Column(name, sa.String(longest), nullable=False)


def upgrade() -> None:
    op.create_table(
        "admission_rounds",
        sa.Column("id", sa.Integer, primary_key=True),
        _text("name", 100),
        sa.Column("opens_on", sa.Date, nullable=False),
        sa.Column("closes_on", sa.Date, nullable=False),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("instructions", sa.Text),
        _ref("created_by", "users", "SET NULL"),
        _time("created_at"),
        sa.CheckConstraint("closes_on >= opens_on", name="ck_admission_round_dates"),
    )
    op.create_index("uq_admission_round_name", "admission_rounds", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "admission_places",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("round_id", "admission_rounds", "CASCADE"),
        _ref("faculty_id", "faculties"),
        sa.Column("seats", sa.Integer),
        sa.UniqueConstraint("round_id", "faculty_id", name="uq_admission_place"),
        sa.CheckConstraint("seats > 0", name="ck_admission_seats"),
    )
    op.create_index("ix_admission_places_faculty", "admission_places", ["faculty_id"])
    op.create_table(
        "applications",
        sa.Column("id", sa.Integer, primary_key=True),
        _text("reference", 16),
        _ref("round_id", "admission_rounds"),
        _ref("faculty_id", "faculties"),
        _text("full_name", 255),
        _text("email", 320),
        _text("phone_number", 20),
        sa.Column("date_of_birth", sa.Date, nullable=False),
        _text("address", 300),
        _text("guardian_name", 255),
        _text("guardian_phone", 20),
        _text("school", 255),
        _text("qualification", 100),
        _text("grade", 50),
        sa.Column("completed_year", sa.Integer, nullable=False),
        sa.Column("photo", sa.LargeBinary, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="submitted"),
        _time("submitted_at"),
        _ref("decided_by", "users", "SET NULL"),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.Text),
        _ref("student_id", "students", nullable=True),
        sa.UniqueConstraint("reference", name="applications_reference_key"),
        sa.UniqueConstraint("student_id", name="applications_student_id_key"),
        sa.CheckConstraint("status IN ('submitted', 'waitlisted', 'accepted', 'rejected', 'withdrawn', 'enrolled')",
                           name="ck_application_status"),
        sa.CheckConstraint("(status = 'enrolled') = (student_id IS NOT NULL)", name="ck_application_enrolled"),
    )
    op.create_index("uq_application_person", "applications", ["round_id", "email"], unique=True,
                    postgresql_where=sa.text("status <> 'withdrawn'"))
    op.create_index("ix_applications_list", "applications", ["round_id", "status", "faculty_id"])
    op.create_index("ix_applications_faculty", "applications", ["faculty_id"])
    op.create_table(
        "application_files",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("application_id", "applications", "CASCADE"),
        _text("file_name", 255),
        _text("stored_name", 64),
        sa.Column("size_bytes", sa.Integer, nullable=False),
    )
    op.create_index("ix_application_files_application_id", "application_files", ["application_id"])
    op.create_table(
        "public_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        _text("kind", 16),
        _text("ip_address", 45),
        _time("created_at"),
    )
    op.create_index("ix_public_requests_ip", "public_requests", ["ip_address", "kind", "created_at"])
    op.create_index("ix_public_requests_created", "public_requests", ["created_at"])
    # Applications hold personal data: only those who already decide what admins may do get it, and can pass it on.
    op.execute("""
        UPDATE admins SET permissions = array_append(permissions, 'manage_admissions')
        WHERE 'manage_admins' = ANY(permissions) AND NOT 'manage_admissions' = ANY(permissions)
    """)


def downgrade() -> None:
    op.execute("UPDATE admins SET permissions = array_remove(permissions, 'manage_admissions')")
    for table in ("public_requests", "application_files", "applications", "admission_places", "admission_rounds"):
        op.drop_table(table)
