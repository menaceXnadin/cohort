"""Classes (faculty + semester) a student belonged to before the current one.

Created by alembic revision ``y20261224_cohort_history``; keep this model in sync with it.
"""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.sql import func

from app.core.database import Base


class StudentCohortPeriod(Base):
    """A finished stay in a class, both dates inclusive. The current class is on ``students``
    (``faculty_id``, ``semester``, ``cohort_since``). Written by ``app.services.cohort_history``."""
    __tablename__ = "student_cohort_periods"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    semester = Column(Integer, nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    reason = Column(String(16), nullable=False)  # why it ended
    changed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_student_cohort_period_dates"),
        CheckConstraint("reason IN ('moved', 'promoted')", name="ck_student_cohort_period_reason"),
        Index("ix_student_cohort_periods_student", "student_id", "start_date"),
        Index("ix_student_cohort_periods_cohort", "faculty_id", "semester", "end_date"),
    )
