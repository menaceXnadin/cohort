"""The university's logo and photos of staff, for documents and ID cards.

Revision ID: q20270110_id_cards
Revises: p20270109_hr
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "q20270110_id_cards"
down_revision = "p20270109_hr"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "university_logo",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("image", sa.LargeBinary, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_university_logo_one"),
    )
    op.create_table(
        "staff_photos",
        sa.Column("staff_id", sa.Integer, sa.ForeignKey("staff.id", ondelete="CASCADE"), primary_key=True, autoincrement=False),
        sa.Column("image", sa.LargeBinary, nullable=False),
        sa.Column("uploaded_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    op.add_column("staff", sa.Column("photo_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("staff", "photo_at")
    op.drop_table("staff_photos")
    op.drop_table("university_logo")
    op.execute("DELETE FROM system_settings WHERE key = 'university'")
