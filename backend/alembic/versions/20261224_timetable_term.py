"""Timetable per term: every timetable slot belongs to one term.

Existing rows go to the term in use: the active term covering today, else the next one, else the
most recent. A database with timetable rows and no term at all gets an inactive holding term.

Revision ID: a20261225_timetable_term
Revises: z20261224_promotion
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op


revision = "a20261225_timetable_term"
down_revision = "z20261224_promotion"
branch_labels = None
depends_on = None

TODAY = "(now() AT TIME ZONE 'Asia/Kathmandu')::date"


def upgrade() -> None:
    op.add_column("class_schedules", sa.Column("term_id", sa.Integer, nullable=True))
    op.execute(f"""
        INSERT INTO semester_configurations (semester_number, academic_year, semester_name, start_date, end_date,
                                             total_weeks, is_current, is_active)
        SELECT 1, extract(year FROM {TODAY})::int, 'Earlier timetable', {TODAY} - 1, {TODAY}, 1, false, false
        WHERE EXISTS (SELECT 1 FROM class_schedules) AND NOT EXISTS (SELECT 1 FROM semester_configurations)
    """)
    op.execute(f"""
        UPDATE class_schedules SET term_id = (
            SELECT id FROM semester_configurations
            ORDER BY is_active IS TRUE DESC,
                     CASE WHEN {TODAY} BETWEEN start_date AND end_date THEN 0 WHEN start_date > {TODAY} THEN 1 ELSE 2 END,
                     CASE WHEN start_date > {TODAY} THEN start_date END,
                     end_date DESC, id DESC
            LIMIT 1)
    """)
    op.alter_column("class_schedules", "term_id", nullable=False)
    op.create_foreign_key("fk_class_schedules_term", "class_schedules", "semester_configurations",
                          ["term_id"], ["id"], ondelete="RESTRICT")
    op.drop_constraint("unique_faculty_time_slot", "class_schedules", type_="unique")
    op.drop_constraint("unique_classroom_time_slot", "class_schedules", type_="unique")
    # Leads with term_id, so it also serves "this term's timetable" lookups.
    op.create_unique_constraint("unique_faculty_time_slot", "class_schedules",
                                ["term_id", "faculty_id", "semester", "day_of_week", "start_time"])
    op.create_unique_constraint("unique_classroom_time_slot", "class_schedules",
                                ["term_id", "classroom", "day_of_week", "start_time"])


def downgrade() -> None:
    # Fails if two terms hold the same slot under one academic_year label: remove one of them first.
    op.drop_constraint("unique_classroom_time_slot", "class_schedules", type_="unique")
    op.drop_constraint("unique_faculty_time_slot", "class_schedules", type_="unique")
    op.create_unique_constraint("unique_faculty_time_slot", "class_schedules",
                                ["faculty_id", "day_of_week", "semester", "academic_year", "start_time"])
    op.create_unique_constraint("unique_classroom_time_slot", "class_schedules",
                                ["classroom", "day_of_week", "start_time", "academic_year"])
    op.drop_constraint("fk_class_schedules_term", "class_schedules", type_="foreignkey")
    op.drop_column("class_schedules", "term_id")
