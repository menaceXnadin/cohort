"""Which guardian may look at which student.

Created by alembic revision ``l20270105_guardians``; keep the model in sync with it.
Written by ``app.services.guardians`` only (docs/system/domain-rules.md §14).
"""
from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.sql import func

from app.core.database import Base


class GuardianLink(Base):
    """A guardian (a user with the role ``guardian``) may see this student's records while the row exists."""
    __tablename__ = "guardian_links"

    id = Column(Integer, primary_key=True)
    guardian_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    relation = Column(String(16), nullable=False)
    email_updates = Column(Boolean, nullable=False, default=True, server_default=text("true"))  # the guardian's choice
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("guardian_id", "student_id", name="uq_guardian_link"),
        CheckConstraint("relation IN ('father', 'mother', 'spouse', 'guardian', 'other')", name="ck_guardian_relation"),
        Index("ix_guardian_links_student", "student_id"),
    )
