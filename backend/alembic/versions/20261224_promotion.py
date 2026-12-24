"""Promotion: how many semesters a faculty has, and when a student graduated.

Revision ID: z20261224_promotion
Revises: y20261224_cohort_history
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "z20261224_promotion"
down_revision = "y20261224_cohort_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("faculties", sa.Column("duration_semesters", sa.Integer, nullable=False, server_default="8"))
    op.create_check_constraint("ck_faculties_duration", "faculties", "duration_semesters BETWEEN 1 AND 8")
    op.add_column("students", sa.Column("graduated_on", sa.Date, nullable=True))


def downgrade() -> None:
    op.drop_column("students", "graduated_on")
    op.drop_constraint("ck_faculties_duration", "faculties", type_="check")
    op.drop_column("faculties", "duration_semesters")
