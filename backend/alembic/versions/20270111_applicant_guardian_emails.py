"""Emails to applicants, who have no account, and evening summaries for guardians.

Revision ID: r20270111_more_emails
Revises: q20270110_id_cards
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "r20270111_more_emails"
down_revision = "q20270110_id_cards"
branch_labels = None
depends_on = None

OLD_KINDS = "kind IN ('password_reset', 'password_changed', 'notification')"
NEW_KINDS = ("kind IN ('password_reset', 'password_changed', 'notification', 'application_received', "
             "'application_decided', 'guardian_summary')")


def upgrade() -> None:
    op.alter_column("email_outbox", "user_id", nullable=True)
    op.add_column("email_outbox", sa.Column("application_id", sa.Integer, sa.ForeignKey("applications.id", ondelete="CASCADE")))
    op.add_column("email_outbox", sa.Column("since", sa.DateTime(timezone=True)))
    op.add_column("email_outbox", sa.Column("until", sa.DateTime(timezone=True)))
    op.drop_constraint("ck_email_outbox_kind", "email_outbox")
    op.create_check_constraint("ck_email_outbox_kind", "email_outbox", NEW_KINDS)
    op.create_check_constraint("ck_email_outbox_recipient", "email_outbox",
                               "num_nonnulls(user_id, application_id) = 1 AND "
                               "(kind IN ('application_received', 'application_decided')) = (application_id IS NOT NULL)")
    op.create_check_constraint("ck_email_outbox_period", "email_outbox",
                               "num_nonnulls(since, until) = CASE WHEN kind = 'guardian_summary' THEN 2 ELSE 0 END")
    op.create_index("ix_email_outbox_application", "email_outbox", ["application_id"],
                    postgresql_where=sa.text("application_id IS NOT NULL"))
    op.add_column("guardian_links", sa.Column("email_updates", sa.Boolean, nullable=False, server_default=sa.text("true")))


def downgrade() -> None:
    op.drop_column("guardian_links", "email_updates")
    op.execute("DELETE FROM email_outbox WHERE kind IN ('application_received', 'application_decided', 'guardian_summary')")
    op.execute("DELETE FROM job_runs WHERE job_name = 'guardian_summaries'")
    op.drop_index("ix_email_outbox_application", "email_outbox")
    op.drop_constraint("ck_email_outbox_period", "email_outbox")
    op.drop_constraint("ck_email_outbox_recipient", "email_outbox")
    op.drop_constraint("ck_email_outbox_kind", "email_outbox")
    op.create_check_constraint("ck_email_outbox_kind", "email_outbox", OLD_KINDS)
    for column in ("until", "since", "application_id"):
        op.drop_column("email_outbox", column)
    op.alter_column("email_outbox", "user_id", nullable=False)
