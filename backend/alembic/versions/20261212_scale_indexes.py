"""Indexes for university-scale data (about 50,000 students, 10M+ attendance records).

Chosen by profiling every GET endpoint against a 50,000-student, 13.8M-record load database
(``backend/scripts/loadtest/``) and reading ``pg_stat_user_indexes`` afterwards:

Added
* ``students(faculty_id, semester)``: every roster, register, finalizer and analytics query selects
  a cohort; without it each one scans the table.
* ``class_schedules(subject_id)``: subject pages and the timetable look slots up by subject.
* ``attendance_records(date, id)``: paged listings sort newest first; a page went from ~410 ms
  (scan + sort of a whole day) to an index-only backward scan (<1 ms).
* ``attendance_records(subject_id, date)``: subject filters had no index starting with subject_id
  (~230 ms -> ~40 ms).
* ``attendance_records(date, session_id, status) WHERE excluded_from_metrics IS FALSE``: daily
  counts (trends, weekly breakdown, sidebar) become index-only scans (30 days: 9-22 s -> ~1 s).
* ``attendance_records(student_id, subject_id, date) INCLUDE (status, session_id)`` for countable
  rows: batch metrics and streaks become index-only (cohort ~200 ms -> ~80 ms; school-wide ~2x).
  The partial predicate must match the metrics queries exactly.
* extended statistics (ndistinct) on ``(student_id, subject_id)`` and ``(date, session_id, status)``
  so the planner estimates the grouped counts correctly (1.38M estimated vs ~300k / ~133k actual)
  and picks parallel streaming aggregates.

Dropped (never used by any endpoint, or now redundant; each costs every attendance write)
* ``idx_attendance_status``, ``idx_attendance_method``: low-cardinality, 0 scans.
* ``idx_attendance_location``: nothing filters on location.
* ``idx_attendance_date_subject_period``: covered by ``(date, id)`` and ``(subject_id, date)``.

Revision ID: s20261212_scale_indexes
Revises: r20261212_timestamptz
Create Date: 2026-12-12
"""
from alembic import op


revision = "s20261212_scale_indexes"
down_revision = "r20261212_timestamptz"
branch_labels = None
depends_on = None

COUNTABLE = "excluded_from_metrics IS FALSE"

NEW_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_students_cohort ON students (faculty_id, semester)",
    "CREATE INDEX IF NOT EXISTS ix_class_schedules_subject_id ON class_schedules (subject_id)",
    "CREATE INDEX IF NOT EXISTS ix_attendance_date_id ON attendance_records (date, id)",
    "CREATE INDEX IF NOT EXISTS ix_attendance_subject_date ON attendance_records (subject_id, date)",
    "CREATE INDEX IF NOT EXISTS ix_attendance_records_day_session_status "
    f"ON attendance_records (date, session_id, status) WHERE {COUNTABLE}",
    "CREATE INDEX IF NOT EXISTS ix_attendance_records_student_subject_cover "
    "ON attendance_records (student_id, subject_id, date) INCLUDE (status, session_id) "
    f"WHERE {COUNTABLE} AND session_id IS NOT NULL",
]
NEW_NAMES = ["ix_students_cohort", "ix_class_schedules_subject_id", "ix_attendance_date_id",
             "ix_attendance_subject_date", "ix_attendance_records_day_session_status",
             "ix_attendance_records_student_subject_cover"]

STATS = {
    "st_attendance_records_student_subject": "student_id, subject_id",
    "st_attendance_records_day_session_status": "date, session_id, status",
}

DROPPED = {
    "idx_attendance_status": "CREATE INDEX idx_attendance_status ON attendance_records (status)",
    "idx_attendance_method": "CREATE INDEX idx_attendance_method ON attendance_records (method)",
    "idx_attendance_location": "CREATE INDEX idx_attendance_location ON attendance_records (location) "
                               "WHERE ((location)::text = 'AUTO_ABSENT_SYSTEM'::text)",
    "idx_attendance_date_subject_period": "CREATE INDEX idx_attendance_date_subject_period "
                                          "ON attendance_records (date, subject_id, period)",
}


def upgrade() -> None:
    for name in DROPPED:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    for ddl in NEW_INDEXES:
        op.execute(ddl)
    for name, cols in STATS.items():
        op.execute(f"CREATE STATISTICS IF NOT EXISTS {name} (ndistinct) ON {cols} FROM attendance_records")
    op.execute("ANALYZE attendance_records")


def downgrade() -> None:
    for name in STATS:
        op.execute(f"DROP STATISTICS IF EXISTS {name}")
    for name in reversed(NEW_NAMES):
        op.execute(f"DROP INDEX IF EXISTS {name}")
    for name, ddl in DROPPED.items():
        op.execute(ddl.replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS", 1))
