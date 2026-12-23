"""Login sessions, failed-login throttling and staff notes about students.

Created by alembic revision ``u20261224_security_hardening``; keep these models in sync with it.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.core.database import Base


class UserSession(Base):
    """One sign-in. Access tokens carry its id (``sid``) and stop working once it is revoked or
    past ``expires_at`` (the absolute lifetime: refreshing a token never extends it)."""
    __tablename__ = "user_sessions"

    id = Column(String(32), primary_key=True)  # uuid4 hex
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_user_sessions_user", "user_id"),
        Index("ix_user_sessions_expires", "expires_at"),
    )


class LoginFailure(Base):
    """A rejected sign-in, kept only as long as the throttle needs it."""
    __tablename__ = "login_failures"

    id = Column(Integer, primary_key=True)
    email = Column(String(320), nullable=False)  # lower-cased, as typed (the account may not exist)
    ip_address = Column(String(45), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("ix_login_failures_email", "email", "created_at"),
        Index("ix_login_failures_ip", "ip_address", "created_at"),
        Index("ix_login_failures_created", "created_at"),
    )


class StudentNote(Base):
    """A staff note about a student. Never shown to students; not editable (append-only log)."""
    __tablename__ = "student_notes"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False)
    author_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name = Column(String(255), nullable=False)
    note = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (Index("ix_student_notes_student", "student_id", "created_at"),)
