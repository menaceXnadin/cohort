"""Leave requests of students, teachers and other staff.

Created by alembic revision ``e20261229_leave``, ``staff_id`` by ``p20270109_hr``; keep the model in sync with it.
Written by ``app.services.leave`` only (docs/system/domain-rules.md §5b).
"""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.core.database import Base


class LeaveRequest(Base):
    """Leave of one student, teacher or other member of staff, on every day from ``start_date`` to ``end_date``."""
    __tablename__ = "leave_requests"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=True)
    teacher_id = Column(Integer, ForeignKey("teachers.id", ondelete="RESTRICT"), nullable=True)
    staff_id = Column(Integer, ForeignKey("staff.id", ondelete="RESTRICT"), nullable=True)  # only who isn't a teacher
    leave_type = Column(String(16), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    reason = Column(Text, nullable=False)  # can be medical: only the person and `manage_leave` admins see it
    status = Column(String(16), nullable=False, default="pending", server_default="pending")
    requested_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)
    cancelled_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancellation_reason = Column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("num_nonnulls(student_id, teacher_id, staff_id) = 1", name="ck_leave_one_person"),
        CheckConstraint("end_date >= start_date", name="ck_leave_date_order"),
        CheckConstraint("leave_type IN ('sick', 'family', 'official', 'other')", name="ck_leave_type"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected', 'cancelled')", name="ck_leave_status"),
        Index("ix_leave_requests_student", "student_id", "start_date"),
        Index("ix_leave_requests_teacher", "teacher_id", "start_date"),
        Index("ix_leave_requests_staff", "staff_id", "start_date"),
        Index("ix_leave_requests_status", "status", "start_date"),
    )
