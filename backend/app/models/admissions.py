"""Admissions: rounds people can apply in, and their applications.

Created by alembic revision ``m20270106_admissions``; keep the models in sync with it.
Written by ``app.services.admissions`` only (docs/system/domain-rules.md §15).
"""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint, text
from sqlalchemy.orm import deferred
from sqlalchemy.sql import func

from app.core.database import Base


class AdmissionRound(Base):
    """A period in which people can apply, for studies that start on ``starts_on``."""
    __tablename__ = "admission_rounds"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    opens_on = Column(Date, nullable=False)
    closes_on = Column(Date, nullable=False)  # the last day to apply
    starts_on = Column(Date, nullable=False)
    instructions = Column(Text, nullable=True)  # shown above the form
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("closes_on >= opens_on", name="ck_admission_round_dates"),
        Index("uq_admission_round_name", text("lower(name)"), unique=True),
    )


class AdmissionPlace(Base):
    """A faculty people can apply to in a round, with its number of seats (NULL = no limit)."""
    __tablename__ = "admission_places"

    id = Column(Integer, primary_key=True)
    round_id = Column(Integer, ForeignKey("admission_rounds.id", ondelete="CASCADE"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    seats = Column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("round_id", "faculty_id", name="uq_admission_place"),
        CheckConstraint("seats > 0", name="ck_admission_seats"),
        Index("ix_admission_places_faculty", "faculty_id"),
    )


class Application(Base):
    """One person's application to one faculty."""
    __tablename__ = "applications"

    id = Column(Integer, primary_key=True)
    reference = Column(String(16), nullable=False, unique=True)  # with the email it opens the status page
    round_id = Column(Integer, ForeignKey("admission_rounds.id", ondelete="RESTRICT"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    full_name = Column(String(255), nullable=False)
    email = Column(String(320), nullable=False)  # lower case
    phone_number = Column(String(20), nullable=False)
    date_of_birth = Column(Date, nullable=False)
    address = Column(String(300), nullable=False)
    guardian_name = Column(String(255), nullable=False)
    guardian_phone = Column(String(20), nullable=False)
    school = Column(String(255), nullable=False)
    qualification = Column(String(100), nullable=False)
    grade = Column(String(50), nullable=False)
    completed_year = Column(Integer, nullable=False)
    photo = deferred(Column(LargeBinary, nullable=False))  # JPEG, as `student_photos` keeps it
    status = Column(String(16), nullable=False, server_default="submitted")
    submitted_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)  # the applicant reads it
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=True, unique=True)

    __table_args__ = (
        CheckConstraint("status IN ('submitted', 'waitlisted', 'accepted', 'rejected', 'withdrawn', 'enrolled')",
                        name="ck_application_status"),
        CheckConstraint("(status = 'enrolled') = (student_id IS NOT NULL)", name="ck_application_enrolled"),
        Index("uq_application_person", "round_id", "email", unique=True, postgresql_where=text("status <> 'withdrawn'")),
        Index("ix_applications_list", "round_id", "status", "faculty_id"),
        Index("ix_applications_faculty", "faculty_id"),
    )


class ApplicationFile(Base):
    """A certificate or other document handed in with an application."""
    __tablename__ = "application_files"

    id = Column(Integer, primary_key=True)
    application_id = Column(Integer, ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    file_name = Column(String(255), nullable=False)
    stored_name = Column(String(64), nullable=False)
    size_bytes = Column(Integer, nullable=False)


class PublicRequest(Base):
    """A request from someone who isn't signed in, kept a day to limit how many one address can send."""
    __tablename__ = "public_requests"

    id = Column(Integer, primary_key=True)
    kind = Column(String(16), nullable=False)
    ip_address = Column(String(45), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("ix_public_requests_ip", "ip_address", "kind", "created_at"),
        Index("ix_public_requests_created", "created_at"),
    )
