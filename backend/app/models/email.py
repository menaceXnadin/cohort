"""Outgoing email queue (``app.services.email_outbox``).

Created by alembic revision ``x20261224_email_outbox``, changed by ``r20270111_more_emails`` and ``s20270112_setup_emails``; keep this model in sync with it.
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
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    application_id = Column(Integer, ForeignKey("applications.id", ondelete="CASCADE"), nullable=True)  # an applicant, without an account
    notification_id = Column(Integer, ForeignKey("enhanced_notifications.id", ondelete="CASCADE"), nullable=True)
    since = Column(DateTime(timezone=True), nullable=True)  # a guardian's summary: news after this,
    until = Column(DateTime(timezone=True), nullable=True)  # up to and including this
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    attempts = Column(Integer, nullable=False, server_default=text("0"))
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    sent_at = Column(DateTime(timezone=True), nullable=True)
    failed_at = Column(DateTime(timezone=True), nullable=True)  # given up (or no longer wanted)
    last_error = Column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('password_reset', 'password_changed', 'account_setup', 'notification', 'application_received', "
                        "'application_decided', 'guardian_summary')", name="ck_email_outbox_kind"),
        CheckConstraint("num_nonnulls(user_id, application_id) = 1 AND "
                        "(kind IN ('application_received', 'application_decided')) = (application_id IS NOT NULL)",
                        name="ck_email_outbox_recipient"),
        CheckConstraint("num_nonnulls(since, until) = CASE WHEN kind = 'guardian_summary' THEN 2 ELSE 0 END",
                        name="ck_email_outbox_period"),
        CheckConstraint("(kind = 'notification') = (notification_id IS NOT NULL)", name="ck_email_outbox_notification"),
        Index("ix_email_outbox_due", "next_attempt_at", "id",
              postgresql_where=text("sent_at IS NULL AND failed_at IS NULL")),
        Index("ix_email_outbox_user", "user_id", "kind", "created_at"),
        Index("ix_email_outbox_application", "application_id", postgresql_where=text("application_id IS NOT NULL")),
        Index("ix_email_outbox_created", "created_at"),
        Index("ix_email_outbox_notification", "notification_id", postgresql_where=text("notification_id IS NOT NULL")),
    )
