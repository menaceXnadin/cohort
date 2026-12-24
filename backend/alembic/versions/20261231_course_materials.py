"""Files and links teachers share with a class.

Revision ID: g20261231_course_materials
Revises: f20261230_setup_links
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op


revision = "g20261231_course_materials"
down_revision = "f20261230_setup_links"
branch_labels = None
depends_on = None


def _ref(name: str, target: str) -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id", ondelete="RESTRICT"), nullable=False)


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def upgrade() -> None:
    op.create_table(
        "course_materials",
        sa.Column("id", sa.Integer, primary_key=True),
        _ref("term_id", "semester_configurations"),
        _ref("faculty_id", "faculties"),
        sa.Column("semester", sa.Integer, nullable=False),
        _ref("subject_id", "subjects"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("url", sa.Text),
        sa.Column("file_name", sa.String(255)),
        sa.Column("stored_name", sa.String(64)),
        sa.Column("size_bytes", sa.BigInteger),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint("num_nonnulls(url, stored_name) = 1", name="ck_material_link_or_file"),
        sa.CheckConstraint("num_nonnulls(file_name, stored_name, size_bytes) IN (0, 3)", name="ck_material_file"),
    )
    op.create_index("ix_course_materials_class", "course_materials", ["term_id", "faculty_id", "semester", "subject_id"])
    op.create_index("ix_course_materials_subject", "course_materials", ["subject_id"])


def downgrade() -> None:
    op.drop_table("course_materials")
