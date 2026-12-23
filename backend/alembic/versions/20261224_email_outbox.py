"""Outgoing email queue.

Revision ID: x20261224_email_outbox
Revises: w20261224_admin_permissions
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "x20261224_email_outbox"
down_revision = "w20261224_admin_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "email_outbox",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("notification_id", sa.Integer,
                  sa.ForeignKey("enhanced_notifications.id", ondelete="CASCADE"), nullable=True),
        sa.Column("created_at", ts, nullable=False, server_default=sa.func.now()),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("next_attempt_at", ts, nullable=False, server_default=sa.func.now()),
        sa.Column("sent_at", ts, nullable=True),
        sa.Column("failed_at", ts, nullable=True),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.CheckConstraint("kind IN ('password_reset', 'password_changed', 'notification')", name="ck_email_outbox_kind"),
        sa.CheckConstraint("(kind = 'notification') = (notification_id IS NOT NULL)", name="ck_email_outbox_notification"),
    )
    op.create_index("ix_email_outbox_due", "email_outbox", ["next_attempt_at", "id"],
                    postgresql_where=sa.text("sent_at IS NULL AND failed_at IS NULL"))
    op.create_index("ix_email_outbox_user", "email_outbox", ["user_id", "kind", "created_at"])
    op.create_index("ix_email_outbox_created", "email_outbox", ["created_at"])
    op.create_index("ix_email_outbox_notification", "email_outbox", ["notification_id"],
                    postgresql_where=sa.text("notification_id IS NOT NULL"))


def downgrade() -> None:
    op.drop_table("email_outbox")
