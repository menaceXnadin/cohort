"""Schema cleanup and integrity: drop dead objects and duplicates, let the DB enforce more rules.

Upgrade
  1. Drop dead objects nothing reads: the three ``students_backup_*`` tables (no PK, no model),
     ``classes`` and ``face_recognition_logs`` (no model, no code), the legacy view
     ``student_attendance_summary`` (counted excluded and unheld rows, so its numbers were
     wrong) and the unused enum ``attendancestatuscalendar``.
  2. Drop duplicate / redundant indexes and constraints. Every dropped index is either a second
     copy of another index or a prefix of a unique index / primary key that already serves the
     same lookups, so reads keep their plans while every write maintains fewer indexes.
  3. ``attendance_audit_log.action``: CHECK against the ``AuditAction`` values.
  4. ``semester_configurations``: EXCLUDE overlapping *active* terms (was enforced only in
     term_service under an advisory lock; now the database guarantees it).
  5. ``attendance_records`` -> ``class_sessions`` composite FK on (session_id, subject_id, date):
     the denormalized subject/date copies can no longer disagree with their session.

Downgrade
  Restores the indexes/constraints dropped in 2 (by their old names) and removes 3-5. The dead
  objects from 1 are not recreated (they held no data the application used).

Revision ID: q20261212_schema_cleanup
Revises: p20261018_face_verification
Create Date: 2026-12-12
"""
from alembic import op


revision = "q20261212_schema_cleanup"
down_revision = "p20261018_face_verification"
branch_labels = None
depends_on = None

AUDIT_ACTIONS = (
    "create", "update", "session_cancelled", "session_uncancelled", "session_submitted",
    "finalize", "legacy_backfill", "metrics_exclusion", "review_cleared", "session_created",
)

# (index name, CREATE statement used by downgrade)
REDUNDANT_INDEXES = [
    ("students_user_id_idx", "CREATE INDEX students_user_id_idx ON students (user_id)"),
    ("idx_students_user_id", "CREATE INDEX idx_students_user_id ON students (user_id)"),
    ("idx_students_student_id", "CREATE INDEX idx_students_student_id ON students (student_id)"),
    ("idx_users_email", "CREATE INDEX idx_users_email ON users (email)"),
    ("idx_admins_user_id", "CREATE INDEX idx_admins_user_id ON admins (user_id)"),
    ("idx_teachers_user_id", "CREATE INDEX idx_teachers_user_id ON teachers (user_id)"),
    ("idx_teachers_teacher_id", "CREATE INDEX idx_teachers_teacher_id ON teachers (teacher_id)"),
    ("idx_system_settings_key", "CREATE INDEX idx_system_settings_key ON system_settings (key)"),
    ("idx_password_reset_token", "CREATE INDEX idx_password_reset_token ON password_reset_tokens (token)"),
    ("idx_attendance_date", "CREATE INDEX idx_attendance_date ON attendance_records (date)"),
] + [
    (f"ix_{t}_id", f"CREATE INDEX ix_{t}_id ON {t} (id)")
    for t in ("subjects", "event_sessions", "session_attendance", "semester_configurations", "calendar_settings",
              "notifications", "marks", "academic_events", "academic_years", "class_schedule_templates",
              "event_attendance", "class_schedules", "faculties")
]


def upgrade() -> None:
    # 1. dead objects
    op.execute("DROP VIEW IF EXISTS student_attendance_summary")
    for table in ("students_backup_20251101_005948", "students_backup_20251101_010133",
                  "students_backup_20251101_010240", "classes", "face_recognition_logs"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("DROP TYPE IF EXISTS attendancestatuscalendar")

    # 2. duplicates
    for name, _ in REDUNDANT_INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    op.execute("ALTER TABLE password_reset_tokens DROP CONSTRAINT IF EXISTS fk_user_id")
    op.execute("ALTER TABLE notification_read_receipts "
               "DROP CONSTRAINT IF EXISTS notification_read_receipts_notification_id_user_id_key")

    # 3. audit action CHECK
    values = ", ".join(f"'{v}'" for v in AUDIT_ACTIONS)
    op.execute(f"ALTER TABLE attendance_audit_log ADD CONSTRAINT ck_audit_action CHECK (action IN ({values}))")

    # 4. no overlapping active terms (range types need no extension for a pure && exclusion)
    op.execute("""
        ALTER TABLE semester_configurations ADD CONSTRAINT ex_semester_configurations_no_overlap
        EXCLUDE USING gist (daterange(start_date, end_date, '[]') WITH &&) WHERE (is_active IS NOT FALSE)
    """)

    # 5. record snapshot columns must match their session
    op.execute("ALTER TABLE class_sessions ADD CONSTRAINT uq_class_session_id_subject_date "
               "UNIQUE (id, subject_id, session_date)")
    op.execute("""
        ALTER TABLE attendance_records ADD CONSTRAINT fk_attendance_session_snapshot
        FOREIGN KEY (session_id, subject_id, date) REFERENCES class_sessions (id, subject_id, session_date)
        ON DELETE RESTRICT NOT VALID
    """)
    op.execute("ALTER TABLE attendance_records VALIDATE CONSTRAINT fk_attendance_session_snapshot")


def downgrade() -> None:
    op.execute("ALTER TABLE attendance_records DROP CONSTRAINT IF EXISTS fk_attendance_session_snapshot")
    op.execute("ALTER TABLE class_sessions DROP CONSTRAINT IF EXISTS uq_class_session_id_subject_date")
    op.execute("ALTER TABLE semester_configurations DROP CONSTRAINT IF EXISTS ex_semester_configurations_no_overlap")
    op.execute("ALTER TABLE attendance_audit_log DROP CONSTRAINT IF EXISTS ck_audit_action")
    op.execute("""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'notification_read_receipts_notification_id_user_id_key') THEN
            ALTER TABLE notification_read_receipts
              ADD CONSTRAINT notification_read_receipts_notification_id_user_id_key UNIQUE (notification_id, user_id);
          END IF;
          IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_user_id') THEN
            ALTER TABLE password_reset_tokens
              ADD CONSTRAINT fk_user_id FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
          END IF;
        END $$
    """)
    for name, create in REDUNDANT_INDEXES:
        op.execute(create.replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS", 1))
