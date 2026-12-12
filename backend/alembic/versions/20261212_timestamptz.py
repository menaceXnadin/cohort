"""Every timestamp column becomes timestamptz.

Sixteen legacy tables still used naive ``timestamp`` columns, written two different ways:
Python ``datetime.utcnow()`` (UTC wall time) by the calendar models and password-reset expiry,
and the database's ``now()`` / ``CURRENT_TIMESTAMP`` (local wall time, because the database
time zone is Asia/Kathmandu) everywhere else. Each column is converted with the zone its values
were actually written in, so every instant is preserved; afterwards PostgreSQL stores absolute
instants and comparisons no longer depend on the server's or the session's time zone.

Downgrade converts back to naive timestamps in the same zones.

Revision ID: r20261212_timestamptz
Revises: q20261212_schema_cleanup
Create Date: 2026-12-12
"""
from alembic import op


revision = "r20261212_timestamptz"
down_revision = "q20261212_schema_cleanup"
branch_labels = None
depends_on = None

UTC = "UTC"
LOCAL = "Asia/Kathmandu"

# (table, column, zone the naive values were written in)
COLUMNS = [
    # calendar models: default=datetime.utcnow
    *[(t, c, UTC) for t in ("academic_events", "event_sessions", "session_attendance", "event_attendance",
                            "calendar_settings", "academic_years", "semester_configurations",
                            "academic_calendar_config", "class_schedule_templates")
      for c in ("created_at", "updated_at")],
    ("session_attendance", "marked_at", UTC),
    ("event_attendance", "marked_at", UTC),
    # password reset: expiry from datetime.utcnow(), created_at from the DB clock
    ("password_reset_tokens", "expires_at", UTC),
    ("password_reset_tokens", "created_at", LOCAL),
    # DB clock (now() / CURRENT_TIMESTAMP in the Asia/Kathmandu session zone) or datetime.now()
    ("enhanced_notifications", "created_at", LOCAL),
    ("enhanced_notifications", "updated_at", LOCAL),
    ("enhanced_notifications", "expires_at", LOCAL),
    ("notification_read_receipts", "read_at", LOCAL),
    ("notification_read_receipts", "dismissed_at", LOCAL),
    ("system_settings", "created_at", LOCAL),
    ("system_settings", "updated_at", LOCAL),
    ("attendance_thresholds", "created_at", LOCAL),
    ("attendance_thresholds", "updated_at", LOCAL),
    ("faculties", "created_at", LOCAL),
    ("teachers", "created_at", LOCAL),
    ("teachers", "updated_at", LOCAL),
]


def _naive_columns(bind) -> set[tuple[str, str]]:
    rows = bind.exec_driver_sql(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND data_type = 'timestamp without time zone'"
    ).all()
    return {(t, c) for t, c in rows}


def upgrade() -> None:
    bind = op.get_bind()
    naive = _naive_columns(bind)
    for table, column, zone in COLUMNS:
        if (table, column) in naive:
            op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE timestamptz "
                       f"USING {column} AT TIME ZONE '{zone}'")
    leftover = _naive_columns(bind) - {("alembic_version", "")}
    if leftover:
        raise RuntimeError(f"naive timestamp columns remain after conversion: {sorted(leftover)}")


def downgrade() -> None:
    for table, column, zone in COLUMNS:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE timestamp "
                   f"USING {column} AT TIME ZONE '{zone}'")
