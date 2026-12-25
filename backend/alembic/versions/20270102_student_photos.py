"""The student's photo from the office, which face registration is compared with.

Revision ID: i20270102_student_photos
Revises: h20270101_face_test
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "i20270102_student_photos"
down_revision = "h20270101_face_test"
branch_labels = None
depends_on = None

_TABLE, _NAME = "face_enrollment_events", "ck_face_events_action"
_OLD = "'enrolled', 'reset', 'deleted', 'duplicate_blocked', 'spoof_blocked'"


def upgrade() -> None:
    op.create_table(
        "student_photos",
        sa.Column("student_id", sa.Integer, sa.ForeignKey("students.id", ondelete="CASCADE"), primary_key=True,
                  autoincrement=False),
        sa.Column("image", sa.LargeBinary, nullable=False),
        sa.Column("uploaded_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.add_column("students", sa.Column("photo_at", sa.DateTime(timezone=True)))
    op.drop_constraint(_NAME, _TABLE, type_="check")
    op.create_check_constraint(_NAME, _TABLE, f"action IN ({_OLD}, 'photo_blocked')")


def downgrade() -> None:
    op.execute(f"DELETE FROM {_TABLE} WHERE action = 'photo_blocked'")
    op.drop_constraint(_NAME, _TABLE, type_="check")
    op.create_check_constraint(_NAME, _TABLE, f"action IN ({_OLD})")
    op.drop_column("students", "photo_at")
    op.drop_table("student_photos")
