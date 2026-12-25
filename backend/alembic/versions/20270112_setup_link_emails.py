"""Emails with the link to choose a first password.

Revision ID: s20270112_setup_emails
Revises: r20270111_more_emails
Create Date: 2026-12-25
"""
from alembic import op


revision = "s20270112_setup_emails"
down_revision = "r20270111_more_emails"
branch_labels = None
depends_on = None

OLD_KINDS = ("kind IN ('password_reset', 'password_changed', 'notification', 'application_received', "
             "'application_decided', 'guardian_summary')")
NEW_KINDS = OLD_KINDS.replace("'password_changed',", "'password_changed', 'account_setup',")


def _kinds(allowed: str) -> None:
    op.drop_constraint("ck_email_outbox_kind", "email_outbox")
    op.create_check_constraint("ck_email_outbox_kind", "email_outbox", allowed)


def upgrade() -> None:
    _kinds(NEW_KINDS)


def downgrade() -> None:
    op.execute("DELETE FROM email_outbox WHERE kind = 'account_setup'")
    _kinds(OLD_KINDS)
