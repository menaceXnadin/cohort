"""Exam results: one sheet per class, subject and term, with a row per student.

Created by alembic revision ``b20261226_results``; keep these models in sync with it.
Written by ``app.services.results`` only (docs/system/domain-rules.md §10).
"""
from sqlalchemy import (
    Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


class ResultSheet(Base):
    __tablename__ = "result_sheets"

    id = Column(Integer, primary_key=True)
    term_id = Column(Integer, ForeignKey("semester_configurations.id", ondelete="RESTRICT"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    semester = Column(Integer, nullable=False)
    subject_id = Column(Integer, ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False)
    status = Column(String(16), nullable=False, default="draft", server_default="draft")
    note = Column(Text, nullable=True)  # why it was sent back
    # Fixed at the first publication, so later changes never alter a published grade
    rules = Column(JSONB, nullable=True)
    credits = Column(Integer, nullable=True)
    submitted_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    published_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("term_id", "faculty_id", "semester", "subject_id", name="uq_result_sheet_class"),
        CheckConstraint("status IN ('draft', 'submitted', 'published')", name="ck_result_sheet_status"),
        CheckConstraint("status <> 'published' OR (rules IS NOT NULL AND credits IS NOT NULL)",
                        name="ck_result_sheet_published"),
        Index("ix_result_sheets_subject", "subject_id"),
    )


class StudentResult(Base):
    """Marks as entered. The grade columns are filled when the sheet is published."""
    __tablename__ = "student_results"

    id = Column(Integer, primary_key=True)
    sheet_id = Column(Integer, ForeignKey("result_sheets.id", ondelete="RESTRICT"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    internal_marks = Column(Numeric(6, 2), nullable=True)
    final_marks = Column(Numeric(6, 2), nullable=True)
    final_absent = Column(Boolean, nullable=False, default=False, server_default="false")
    percentage = Column(Numeric(5, 2), nullable=True)
    letter = Column(String(4), nullable=True)
    grade_points = Column(Numeric(4, 2), nullable=True)
    passed = Column(Boolean, nullable=True)
    updated_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("sheet_id", "student_id", name="uq_student_result"),
        CheckConstraint("internal_marks >= 0 AND final_marks >= 0", name="ck_student_result_marks"),
        CheckConstraint("NOT (final_absent AND final_marks IS NOT NULL)", name="ck_student_result_absent"),
        Index("ix_student_results_student", "student_id"),
    )


class SubjectRetake(Base):
    """A student who failed a subject sits it again with this class, in this term. They are graded
    on that class's sheet but aren't on its attendance register. Written by ``app.services.retakes``."""
    __tablename__ = "subject_retakes"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    term_id = Column(Integer, ForeignKey("semester_configurations.id", ondelete="RESTRICT"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    semester = Column(Integer, nullable=False)
    subject_id = Column(Integer, ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("student_id", "term_id", "subject_id", name="uq_subject_retake"),
        Index("ix_subject_retakes_class", "term_id", "faculty_id", "semester", "subject_id"),
    )
