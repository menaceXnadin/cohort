"""Allow the ``review_flagged`` audit action (finalizer: low-turnout sessions go to review).

Revision ID: t20261223_low_turnout_review
Revises: s20261212_scale_indexes
Create Date: 2026-12-23
"""
from alembic import op


revision = "t20261223_low_turnout_review"
down_revision = "s20261212_scale_indexes"
branch_labels = None
depends_on = None

OLD_ACTIONS = (
    "create", "update", "session_cancelled", "session_uncancelled", "session_submitted", "session_created",
    "finalize", "legacy_backfill", "metrics_exclusion", "review_cleared",
)
NEW_ACTIONS = OLD_ACTIONS + ("review_flagged",)


def _replace_check(actions, suffix: str = "") -> None:
    values = ", ".join(f"'{v}'" for v in actions)
    op.execute("ALTER TABLE attendance_audit_log DROP CONSTRAINT IF EXISTS ck_audit_action")
    op.execute(f"ALTER TABLE attendance_audit_log ADD CONSTRAINT ck_audit_action CHECK (action IN ({values})){suffix}")


def upgrade() -> None:
    _replace_check(NEW_ACTIONS)


def downgrade() -> None:
    # NOT VALID: audit history is never deleted, so existing ``review_flagged`` rows may remain.
    _replace_check(OLD_ACTIONS, " NOT VALID")
