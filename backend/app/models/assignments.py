"""Assignments: work a teacher sets for one class, what the students hand in, and the marks.

Created by alembic revision ``j20270103_assignments``; keep the models in sync with it.
Written by ``app.services.assignments`` only (docs/system/domain-rules.md §12).
"""
from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.core.database import Base


class Assignment(Base):
    __tablename__ = "assignments"

    id = Column(Integer, primary_key=True)
    term_id = Column(Integer, ForeignKey("semester_configurations.id", ondelete="RESTRICT"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    semester = Column(Integer, nullable=False)
    subject_id = Column(Integer, ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False)
    title = Column(String(200), nullable=False)
    instructions = Column(Text, nullable=True)
    due_at = Column(DateTime(timezone=True), nullable=False)
    allow_late = Column(Boolean, nullable=False, server_default="true")
    max_marks = Column(Numeric(6, 2), nullable=True)  # none: feedback only
    file_name = Column(String(255), nullable=True)  # an optional file with the task
    stored_name = Column(String(64), nullable=True)
    size_bytes = Column(BigInteger, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("max_marks > 0", name="ck_assignment_max_marks"),
        CheckConstraint("num_nonnulls(file_name, stored_name, size_bytes) IN (0, 3)", name="ck_assignment_file"),
        Index("ix_assignments_class", "term_id", "faculty_id", "semester", "subject_id"),
        Index("ix_assignments_subject", "subject_id"),
    )


class AssignmentSubmission(Base):
    """What a student handed in; handing in again replaces it."""
    __tablename__ = "assignment_submissions"

    id = Column(Integer, primary_key=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id", ondelete="RESTRICT"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    text = Column(Text, nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("assignment_id", "student_id", name="uq_assignment_submission"),
        Index("ix_assignment_submissions_student", "student_id"),
    )


class SubmissionFile(Base):
    __tablename__ = "assignment_submission_files"

    id = Column(Integer, primary_key=True)
    submission_id = Column(Integer, ForeignKey("assignment_submissions.id", ondelete="CASCADE"), nullable=False)
    file_name = Column(String(255), nullable=False)
    stored_name = Column(String(64), nullable=False)
    size_bytes = Column(BigInteger, nullable=False)

    __table_args__ = (Index("ix_assignment_submission_files_submission", "submission_id"),)


class AssignmentMark(Base):
    """The teacher's answer. While it exists the student can't change their work."""
    __tablename__ = "assignment_marks"

    id = Column(Integer, primary_key=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id", ondelete="RESTRICT"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    marks = Column(Numeric(6, 2), nullable=True)
    feedback = Column(Text, nullable=True)
    marked_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    marked_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("marks >= 0", name="ck_assignment_marks"),
        UniqueConstraint("assignment_id", "student_id", name="uq_assignment_mark"),
        Index("ix_assignment_marks_student", "student_id"),
    )
