"""Let the face attempt log hold students' own face tests.

Revision ID: h20270101_face_test
Revises: g20261231_course_materials
Create Date: 2026-12-25
"""
from alembic import op


revision = "h20270101_face_test"
down_revision = "g20261231_course_materials"
branch_labels = None
depends_on = None

_TABLE, _NAME = "face_verification_attempts", "ck_face_attempts_purpose"


def upgrade() -> None:
    op.drop_constraint(_NAME, _TABLE, type_="check")
    op.create_check_constraint(_NAME, _TABLE, "purpose IN ('checkin', 'verify', 'enrolment', 'test')")


def downgrade() -> None:
    op.execute(f"DELETE FROM {_TABLE} WHERE purpose = 'test'")
    op.drop_constraint(_NAME, _TABLE, type_="check")
    op.create_check_constraint(_NAME, _TABLE, "purpose IN ('checkin', 'verify', 'enrolment')")
