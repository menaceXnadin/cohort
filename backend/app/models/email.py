"""Outgoing email queue (``app.services.email_outbox``).

Created by alembic revision ``x20261224_email_outbox``; keep this model in sync with it.
"""
from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.sql import func

from app.core.database import Base


class EmailOutbox(Base):
    """One email to one person. Holds what to send, never the text: it is written when the mail goes
    out, so no reset link is ever stored."""
    __tablename__ = "email_outbox"

    id = Column(Integer, primary_key=True)
    kind = Column(String(32), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    notification_id = Column(Integer, ForeignKey("enhanced_notifications.id", ondelete="CASCADE"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    attempts = Column(Integer, nullable=False, server_default=text("0"))
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    sent_at = Column(DateTime(timezone=True), nullable=True)
    failed_at = Column(DateTime(timezone=True), nullable=True)  # given up (or no longer wanted)
    last_error = Column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('password_reset', 'password_changed', 'notification')", name="ck_email_outbox_kind"),
        CheckConstraint("(kind = 'notification') = (notification_id IS NOT NULL)", name="ck_email_outbox_notification"),
        Index("ix_email_outbox_due", "next_attempt_at", "id",
              postgresql_where=text("sent_at IS NULL AND failed_at IS NULL")),
        Index("ix_email_outbox_user", "user_id", "kind", "created_at"),
        Index("ix_email_outbox_created", "created_at"),
        Index("ix_email_outbox_notification", "notification_id", postgresql_where=text("notification_id IS NOT NULL")),
    )
