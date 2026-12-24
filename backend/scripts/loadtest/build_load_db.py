"""Build ``attendancedb_load``: a large-university-scale database for performance work.

Usage (from backend/)::

    venv/Scripts/python.exe -m scripts.loadtest.build_load_db [--students 50000] [--faculties 20]

The schema is built exactly like the test harness (baseline.sql + seed + alembic upgrade head),
behind the same database-name guard, so the live ``attendancedb`` is never touched. The data is
synthetic and set-based (generate_series), shaped like a live term:

* ``--faculties`` x 8 semesters cohorts, students spread evenly; 6 subjects per cohort,
  4 one-hour classes per subject per week (Sunday-Friday), every class with a teacher.
* One term covering today; ``tracking_start_date`` = term start; two holidays.
* Every expected session from term start to today. Past sessions: ~95% held, ~5% unrecorded;
  holidays cancelled. Held sessions before today are finalized; today's are left for the finalizer.
* One record per (held session, cohort student): ~84% present, ~8% late, ~8% absent, with
  realistic sources (student_face, teacher, system_auto).

All logins use the password ``LoadTest123!`` (admin: ``admin@load.test``; teachers
``t<n>@load.test``; students ``s<n>@load.test``).
"""
from __future__ import annotations

import argparse
import os
import time as _time
from datetime import date, datetime, timedelta

LOAD_DB_NAME = "attendancedb_load"
TZ = "Asia/Kathmandu"
PASSWORD = "LoadTest123!"
SEMESTERS = 8
SUBJECTS_PER_COHORT = 6
SLOTS = ("09:00", "10:00", "11:00", "13:00")  # 4 periods/day, Sunday..Friday -> 24 slots/week
DAYS = ("SUNDAY", "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY")


def log(msg: str, t0: float) -> None:
    print(f"[{_time.perf_counter() - t0:7.1f}s] {msg}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--students", type=int, default=50_000)
    ap.add_argument("--faculties", type=int, default=20)
    ap.add_argument("--teachers", type=int, default=600)
    ap.add_argument("--term-start", type=date.fromisoformat, default=date(2026, 9, 13))
    ap.add_argument("--term-end", type=date.fromisoformat, default=date(2027, 1, 15))
    args = ap.parse_args()

    os.environ["ATTENDAI_TEST_DB_NAME"] = LOAD_DB_NAME
    from tests.support.testenv import configure_environment

    cfg = configure_environment()  # must run before anything imports app
    from tests.support.database import _connect_test_db, build_test_database
    import bcrypt

    t0 = _time.perf_counter()
    timings = build_test_database(cfg.name, cfg.sync_url_str)
    log(f"schema built (alembic head {timings.get('alembic_head')})", t0)

    from app.core.clock import app_now

    now = app_now()
    today = now.date()
    if not (args.term_start <= today <= args.term_end):
        raise SystemExit(f"today ({today}) must lie inside the term {args.term_start}..{args.term_end}")
    pw_hash = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()
    cohorts = args.faculties * SEMESTERS
    per_cohort = max(1, args.students // cohorts)

    conn = _connect_test_db(cfg.name)
    conn.rollback()  # _connect_test_db leaves its check query open
    cur = conn.cursor()

    def run(sql: str, params: dict | None = None, msg: str | None = None) -> None:
        cur.execute(sql, params or {})
        conn.commit()
        if msg:
            log(msg, t0)

    p = {
        "pw": pw_hash, "fac": args.faculties, "sem": SEMESTERS, "per": per_cohort, "nsub": SUBJECTS_PER_COHORT,
        "teachers": args.teachers, "ts": args.term_start, "te": args.term_end, "today": today,
        "now": now, "tz": TZ, "exam_start": args.term_end - timedelta(days=11),
    }

    # ---------------------------------------------------------------- people + catalog
    run("""
        INSERT INTO users (email, full_name, hashed_password, role, is_active, created_at)
        VALUES ('admin@load.test', 'Load Admin', %(pw)s, 'admin', true, '2026-08-01');
        INSERT INTO admins (user_id, admin_id, name)
        SELECT id, 'ADM-1', 'Load Admin' FROM users WHERE email = 'admin@load.test';
        INSERT INTO faculties (name, code)
        SELECT 'Faculty ' || f, 'F' || lpad(f::text, 2, '0') FROM generate_series(1, %(fac)s) f;
        INSERT INTO users (email, full_name, hashed_password, role, is_active, created_at)
        SELECT 't' || n || '@load.test', 'Teacher ' || n, %(pw)s, 'faculty', true, '2026-08-01'
        FROM generate_series(1, %(teachers)s) n;
        INSERT INTO teachers (user_id, teacher_id, name, faculty_id)
        SELECT u.id, 'T' || lpad(substr(u.email, 2, strpos(u.email, '@') - 2), 5, '0'), u.full_name,
               (SELECT min(id) FROM faculties)
        FROM users u WHERE u.role = 'faculty';
    """, p, "admin, faculties, teachers")

    run("""
        INSERT INTO subjects (name, code, faculty_id, credits)
        SELECT f.name || ' S' || s || ' Subject ' || k, f.code || '-S' || s || '-' || k, f.id, 3
        FROM faculties f, generate_series(1, %(sem)s) s, generate_series(1, %(nsub)s) k;
    """, p, "subjects")

    run("""
        INSERT INTO users (email, full_name, hashed_password, role, is_active, created_at)
        SELECT 's' || n || '@load.test', 'Student ' || n, %(pw)s, 'student', true, '2026-08-01'
        FROM generate_series(1, %(fac)s * %(sem)s * %(per)s) n;
        INSERT INTO students (user_id, student_id, faculty, faculty_id, semester, year, batch, created_at)
        SELECT u.id, 'STU' || lpad(x.n::text, 7, '0'), f.name, f.id, x.sem, (x.sem + 1) / 2, 2026, '2026-08-01'
        FROM (SELECT substr(email, 2, strpos(email, '@') - 2)::int AS n, id FROM users WHERE role = 'student') u0
        JOIN users u ON u.id = u0.id
        CROSS JOIN LATERAL (SELECT u0.n,
                                   ((u0.n - 1) / %(per)s) %% %(sem)s + 1 AS sem,
                                   ((u0.n - 1) / %(per)s) / %(sem)s AS fidx) x
        JOIN (SELECT id, name, row_number() OVER (ORDER BY id) - 1 AS idx FROM faculties) f ON f.idx = x.fidx;
    """, p, f"{cohorts * per_cohort} students in {cohorts} cohorts of {per_cohort}")

    # ---------------------------------------------------------------- term and timetable
    run("""
        INSERT INTO semester_configurations (semester_name, semester_number, academic_year, start_date, end_date,
                                             exam_week_start, exam_week_end, is_active, is_current)
        VALUES ('Load Term', 1, 2026, %(ts)s, %(te)s, %(exam_start)s, %(te)s, true, true);
    """, p, "term")
    slots_sql = ", ".join(f"({i}, '{DAYS[i // len(SLOTS)]}', '{SLOTS[i % len(SLOTS)]}')"
                          for i in range(len(DAYS) * len(SLOTS)))
    run(f"""
        INSERT INTO class_schedules (term_id, subject_id, faculty_id, teacher_id, day_of_week, start_time, end_time,
                                     semester, academic_year, is_active)
        SELECT (SELECT id FROM semester_configurations), sub.id, sub.faculty_id,
               (SELECT id FROM teachers ORDER BY id OFFSET (sub.id %% %(teachers)s) LIMIT 1),
               sl.day::day_of_week, sl.start::time, sl.start::time + interval '1 hour',
               sub.sem, 2026, true
        FROM (SELECT id, faculty_id,
                     split_part(code, '-S', 2)::text AS rest,
                     split_part(split_part(code, '-S', 2), '-', 1)::int AS sem,
                     split_part(split_part(code, '-S', 2), '-', 2)::int AS k
              FROM subjects) sub
        JOIN (VALUES {slots_sql}) AS sl(i, day, start) ON (sl.i %% %(nsub)s) + 1 = sub.k;
    """, p, "timetable")

    # ---------------------------------------------------------------- policy, holidays
    run("""
        UPDATE system_settings SET value = jsonb_set(value, '{tracking_start_date}', to_jsonb(%(ts)s::text))
        WHERE key = 'attendance_policy';
        INSERT INTO academic_events (title, event_type, start_date, end_date, is_all_day, color_code, created_by, is_active)
        SELECT t, 'HOLIDAY', s, e, true, '#d13438', (SELECT id FROM users WHERE email = 'admin@load.test'), true
        FROM (VALUES ('Dashain break', %(ts)s::date + 37, %(ts)s::date + 41),
                     ('Tihar', %(ts)s::date + 57, %(ts)s::date + 57)) h(t, s, e);
    """, p, "term, policy, holidays")

    # ---------------------------------------------------------------- sessions
    run("""
        INSERT INTO class_sessions (schedule_id, kind, subject_id, faculty_id, semester, term_id, session_date,
                                    start_time, end_time, teacher_id, status, attendance_taken_at, finalized_at,
                                    cancelled_at, cancellation_reason, cancelled_by_event_id)
        SELECT cs.id, 'regular', cs.subject_id, cs.faculty_id, cs.semester, term.id, d::date,
               cs.start_time, cs.end_time, cs.teacher_id,
               CASE WHEN hol.id IS NOT NULL THEN 'cancelled'
                    WHEN ((d::date + cs.end_time + interval '15 min') AT TIME ZONE %(tz)s) > %(now)s THEN 'scheduled'
                    WHEN (cs.id * 7919 + (d::date - %(ts)s::date) * 104729) %% 100 < 5 THEN 'scheduled'
                    ELSE 'held' END,
               NULL, NULL,
               CASE WHEN hol.id IS NOT NULL THEN %(now)s END,
               CASE WHEN hol.id IS NOT NULL THEN hol.title END,
               hol.id
        FROM class_schedules cs
        CROSS JOIN generate_series(%(ts)s::date, %(today)s::date, interval '1 day') d
        CROSS JOIN (SELECT id FROM semester_configurations LIMIT 1) term
        LEFT JOIN academic_events hol ON hol.event_type = 'HOLIDAY' AND d::date BETWEEN hol.start_date AND hol.end_date
        WHERE upper(trim(to_char(d, 'DAY'))) = cs.day_of_week::text;
        UPDATE class_sessions
        SET attendance_taken_at = (session_date + start_time) AT TIME ZONE %(tz)s,
            finalized_at = CASE WHEN session_date < %(today)s THEN (session_date + end_time + interval '20 min') AT TIME ZONE %(tz)s END
        WHERE status = 'held';
    """, p, "class sessions")

    # ---------------------------------------------------------------- attendance records, one day at a time
    # The rows are valid by construction: skip the foreign key checks, and build the indexes afterwards.
    cur.execute("SET session_replication_role = replica")
    cur.execute("""
        SELECT i.indexrelid::regclass::text, pg_get_indexdef(i.indexrelid) FROM pg_index i
        WHERE i.indrelid = 'attendance_records'::regclass
          AND NOT EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conindid = i.indexrelid)
    """)
    indexes = cur.fetchall()
    for name, _ in indexes:
        cur.execute(f"DROP INDEX {name}")
    conn.commit()
    cur.execute("SELECT DISTINCT session_date FROM class_sessions WHERE status = 'held' ORDER BY 1")
    days = [r[0] for r in cur.fetchall()]
    total = 0
    for i, d in enumerate(days, 1):
        cur.execute("""
            INSERT INTO attendance_records (student_id, session_id, subject_id, date, time_slot, status, source, method,
                                            location, marked_by, time_in, notes, excluded_from_metrics, created_at)
            SELECT st.id, s.id, s.subject_id, s.session_date,
                   to_char(s.start_time, 'HH24:MI') || '-' || to_char(s.end_time, 'HH24:MI'),
                   r.status::attendance_status,
                   r.source,
                   (CASE r.source WHEN 'student_face' THEN 'face' WHEN 'system_auto' THEN 'other' ELSE 'manual' END)::attendance_method,
                   CASE WHEN r.source = 'system_auto' THEN 'AUTO_ABSENT_SYSTEM' END,
                   NULL,
                   CASE WHEN r.source = 'student_face' THEN (s.session_date + s.start_time) AT TIME ZONE %(tz)s END,
                   CASE WHEN r.source = 'system_auto' THEN 'Auto-marked absent: no check-in recorded for a held session' END,
                   false,
                   (s.session_date + s.start_time) AT TIME ZONE %(tz)s
            FROM class_sessions s
            JOIN students st ON st.faculty_id = s.faculty_id AND st.semester = s.semester
            CROSS JOIN LATERAL (SELECT (st.id * 2654435761 + s.id::bigint * 40503) %% 100 AS h) hv
            CROSS JOIN LATERAL (SELECT
                CASE WHEN hv.h < 84 THEN 'present' WHEN hv.h < 92 THEN 'late' ELSE 'absent' END AS status,
                CASE WHEN hv.h < 92 THEN (CASE WHEN hv.h %% 10 < 7 THEN 'student_face' ELSE 'teacher' END)
                     WHEN s.finalized_at IS NOT NULL AND hv.h < 98 THEN 'system_auto'
                     ELSE 'teacher' END AS source) r
            WHERE s.status = 'held' AND s.session_date = %(d)s
              AND NOT (s.finalized_at IS NULL AND r.source = 'system_auto');
        """, {"d": d, "tz": TZ})
        total += cur.rowcount
        conn.commit()
        if i % 10 == 0 or i == len(days):
            log(f"records: {i}/{len(days)} days, {total:,} rows", t0)

    cur.execute("SET maintenance_work_mem = '1GB'")
    for name, definition in indexes:
        run(definition, None, f"index {name}")
    cur.execute("SET session_replication_role = DEFAULT")
    conn.commit()
    conn.autocommit = True
    cur.execute("VACUUM ANALYZE")
    cur.execute("""
        SELECT relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid))
        FROM pg_stat_user_tables WHERE n_live_tup > 0 ORDER BY pg_total_relation_size(relid) DESC LIMIT 8
    """)
    for name, rows, size in cur.fetchall():
        print(f"  {name:32s} {rows:>12,} rows  {size}")
    cur.execute("SELECT pg_size_pretty(pg_database_size(current_database()))")
    log(f"done; database size {cur.fetchone()[0]}", t0)
    conn.close()


if __name__ == "__main__":
    main()
