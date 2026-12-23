"""Who changed what outside attendance (attendance has its own ``attendance_audit_log``).

Created by alembic revision ``v20261224_audit_log``; keep this model in sync with it.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


class AuditLog(Base):
    """One change to a person, setting, term, timetable or event. Append-only: written by
    ``app.services.audit_log``, never edited or deleted by the application."""
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True)
    # NULL = the system (scheduler, set-up command) or an account that was deleted since.
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_name = Column(String(255), nullable=False)
    actor_role = Column(String(16), nullable=True)
    action = Column(String(32), nullable=False)
    entity_type = Column(String(32), nullable=False)
    # Plain id (no FK) so the history survives the row it describes.
    entity_id = Column(Integer, nullable=True)
    summary = Column(Text, nullable=False)
    # {field: {"old": ..., "new": ...}}; a side is left out when there was none or it isn't known.
    changes = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("ix_audit_log_entity", "entity_type", "entity_id", "id"),
        Index("ix_audit_log_actor", "actor_user_id", "id"),
        Index("ix_audit_log_created", "created_at"),
    )
