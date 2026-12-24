"""Exams: rooms, the timetable, seats and exceptions to who may sit.

Created by alembic revision ``d20261228_exams``; keep these models in sync with it.
Written by ``app.services.exams`` only (docs/system/domain-rules.md §10b).
"""
from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text, Time, UniqueConstraint,
)
from sqlalchemy.sql import func

from app.core.database import Base


class ExamRoom(Base):
    __tablename__ = "exam_rooms"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    capacity = Column(Integer, nullable=False)  # seats that can be used in an exam
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("capacity > 0", name="ck_exam_room_capacity"),
        Index("uq_exam_room_name", func.lower(name), unique=True),
    )


class Exam(Base):
    """The final exam of one class in one subject and term."""
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True)
    term_id = Column(Integer, ForeignKey("semester_configurations.id", ondelete="RESTRICT"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    semester = Column(Integer, nullable=False)
    subject_id = Column(Integer, ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False)
    exam_date = Column(Date, nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    status = Column(String(16), nullable=False, default="draft", server_default="draft")
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("term_id", "faculty_id", "semester", "subject_id", name="uq_exam_class"),
        CheckConstraint("end_time > start_time", name="ck_exam_time_order"),
        CheckConstraint("status IN ('draft', 'published')", name="ck_exam_status"),
        Index("ix_exams_date", "exam_date"),
        Index("ix_exams_subject", "subject_id"),
    )


class ExamRoomBooking(Base):
    """A room used by an exam and the teacher who watches over it. Exams can share a room."""
    __tablename__ = "exam_room_bookings"

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    room_id = Column(Integer, ForeignKey("exam_rooms.id", ondelete="RESTRICT"), nullable=False)
    invigilator_id = Column(Integer, ForeignKey("teachers.id", ondelete="RESTRICT"), nullable=True)

    __table_args__ = (
        UniqueConstraint("exam_id", "room_id", name="uq_exam_room_booking"),
        Index("ix_exam_room_bookings_room", "room_id"),
        Index("ix_exam_room_bookings_invigilator", "invigilator_id"),
    )


class ExamSeat(Base):
    """Worked out from the class list and the rooms, so it isn't in the change log."""
    __tablename__ = "exam_seats"

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    room_id = Column(Integer, ForeignKey("exam_rooms.id", ondelete="RESTRICT"), nullable=False)
    seat_no = Column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("exam_id", "student_id", name="uq_exam_seat_student"),
        UniqueConstraint("exam_id", "room_id", "seat_no", name="uq_exam_seat"),
        CheckConstraint("seat_no > 0", name="ck_exam_seat_no"),
        Index("ix_exam_seats_student", "student_id"),
        Index("ix_exam_seats_room", "room_id"),
    )


class ExamDecision(Base):
    """An administrator's exception to the attendance rule for one student and exam."""
    __tablename__ = "exam_decisions"

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    allowed = Column(Boolean, nullable=False)
    reason = Column(Text, nullable=False)
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("exam_id", "student_id", name="uq_exam_decision"),
        Index("ix_exam_decisions_student", "student_id"),
    )
