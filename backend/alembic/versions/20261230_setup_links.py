"""Links that let a new account set its first password.

Revision ID: f20261230_setup_links
Revises: e20261229_leave
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "f20261230_setup_links"
down_revision = "e20261229_leave"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("password_reset_tokens", sa.Column("purpose", sa.String(16), nullable=False, server_default="reset"))
    op.create_check_constraint("ck_password_reset_purpose", "password_reset_tokens", "purpose IN ('reset', 'setup')")


def downgrade() -> None:
    op.drop_constraint("ck_password_reset_purpose", "password_reset_tokens", type_="check")
    op.drop_column("password_reset_tokens", "purpose")
