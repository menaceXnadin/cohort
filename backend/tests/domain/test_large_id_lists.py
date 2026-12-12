"""Batch metrics at university scale (DOMAIN_RULES §8): id lists larger than asyncpg's 32,767
bind-parameter cap, and the SQL-side shortcuts must give the same numbers as the plain forms."""
from __future__ import annotations

from datetime import date, time

import pytest

from app.services.accurate_attendance_calculator import counts_by_date, countable_student_day_rows
from app.services.attendance_metrics import (
    compute_streaks_batch,
    compute_student_metrics,
    compute_students_by_subject,
    compute_students_overall,
)
from app.services.streak_badge_system import batch_streaks

from .conftest import MON, NEXT_MON, TERM_START, TUE, WED, at, insert_record, insert_session

pytestmark = pytest.mark.integration

REPORT_NOW = at(date(2026, 3, 20), 12)
MANY = 40_000  # > 32,767: an expanding IN would need one bind parameter per id


async def _sess(factory, env, d, *, subject=None, status="held", start=time(9), end=time(10), **kw):
    return await insert_session(factory, subject=subject or env.subject, faculty=env.faculty, session_date=d,
                                status=status, start=start, end=end, teacher=env.teacher, term=env.term, **kw)


async def _scenario(factory, env):
    """Three regular students, one late joiner (enrolled TUE) with a record before enrollment,
    an excluded record, a not-ok day (subject2 absent on WED), and records in a cancelled and in a
    scheduled (not held) session."""
    joiner = await factory.student(faculty=env.faculty, semester=1, enrolled_on=TUE)
    mon, wed, nmon = [await _sess(factory, env, d) for d in (MON, WED, NEXT_MON)]
    wed2 = await _sess(factory, env, WED, subject=env.subject2, start=time(11), end=time(12))
    cancelled = await _sess(factory, env, date(2026, 3, 11), status="cancelled", cancellation_reason="x")
    s1, s2, s3 = env.students
    for stu, statuses in ((s1, ("present", "present", "present", "absent")),
                          (s2, ("present", "late", "present", "present")),
                          (s3, ("absent", "present", "late", "excused"))):
        for sess, st in zip((mon, wed, nmon, wed2), statuses):
            await insert_record(factory, student=stu, session=sess, status=st)
    await insert_record(factory, student=s2, session=cancelled, status="excused", source="admin")
    scheduled = await _sess(factory, env, date(2026, 3, 16), status="scheduled")
    await insert_record(factory, student=s1, session=scheduled, status="present")  # session not held: never counts
    await insert_record(factory, student=joiner, session=mon, status="present")  # before enrollment: never counts
    subject3 = await factory.subject(faculty=env.faculty)  # only a pre-enrollment session for the joiner
    only_mon = await _sess(factory, env, MON, subject=subject3, start=time(13), end=time(14))
    await insert_record(factory, student=joiner, session=only_mon, status="present")
    await insert_record(factory, student=joiner, session=wed, status="present")
    await insert_record(factory, student=joiner, session=nmon, status="present",
                        excluded_from_metrics=True, exclusion_reason="admin")
    return [s1, s2, s3, joiner]


def _many_ids(real_ids):
    """``MANY`` ids: the real ones plus ids that match no student."""
    fake_start = max(real_ids) + 1_000_000
    return list(real_ids) + list(range(fake_start, fake_start + MANY - len(real_ids)))


class TestMoreIdsThanBindParameters:
    async def test_students_overall_with_40000_ids(self, db, env, factory, frozen_now):
        frozen_now(REPORT_NOW)
        students = await _scenario(factory, env)
        ids = _many_ids([s.id for s in students])
        batch = await compute_students_overall(db, ids)
        assert set(batch["students"]) == {s.id for s in students}  # unknown ids select nothing
        for s in students:
            single = (await compute_student_metrics(db, s.id)).overall
            got = batch["students"][s.id]
            for k in ("percentage", "considered", "attended", "excused", "cancelled_sessions", "unrecorded",
                      "eligible", "band", "total_classes"):
                assert got[k] == single[k], (s.id, k)

    async def test_students_by_subject_with_40000_ids(self, db, env, factory, frozen_now):
        frozen_now(REPORT_NOW)
        students = await _scenario(factory, env)
        by_subject = await compute_students_by_subject(db, _many_ids([s.id for s in students]))
        for s in students:
            single = (await compute_student_metrics(db, s.id)).per_subject
            assert [(r["subject_id"], r["considered"], r["attended"], r["excused"]) for r in by_subject["students"][s.id]] \
                == [(r["subject_id"], r["considered"], r["attended"], r["excused"]) for r in single]

    async def test_day_helpers_with_40000_ids(self, db, env, factory, frozen_now):
        frozen_now(REPORT_NOW)
        students = await _scenario(factory, env)
        ids = _many_ids([s.id for s in students])
        start, end = TERM_START, REPORT_NOW.date()
        many = await counts_by_date(db, start, end, student_ids=ids)
        few = await counts_by_date(db, start, end, student_ids=[s.id for s in students])
        assert {d: vars(c) for d, c in many.items()} == {d: vars(c) for d, c in few.items()}
        assert sorted(await countable_student_day_rows(db, start, end, student_ids=ids)) == \
            sorted(await countable_student_day_rows(db, start, end, student_ids=[s.id for s in students]))


class TestSchoolWideShortcuts:
    async def test_unscoped_counts_by_date_equal_scoped(self, db, env, factory, frozen_now):
        """School-wide = all records minus records before enrollment; must equal the joined form."""
        frozen_now(REPORT_NOW)
        await _scenario(factory, env)
        start, end = TERM_START, REPORT_NOW.date()
        school = await counts_by_date(db, start, end)
        cohort = await counts_by_date(db, start, end, faculty_id=env.faculty.id)
        assert {d: vars(c) for d, c in school.items() if any(vars(c).values())} == \
            {d: vars(c) for d, c in cohort.items() if any(vars(c).values())}
        # the joiner's MON records (before enrollment) are not counted; WED: 3 students + joiner
        assert school[MON].absent == 1 and school[MON].present == 2
        assert (school[WED].present, school[WED].late, school[WED].absent, school[WED].excused) == (4, 1, 1, 1)
        assert date(2026, 3, 11) not in school or school[date(2026, 3, 11)].excused == 0  # cancelled session
        assert date(2026, 3, 16) not in school or school[date(2026, 3, 16)].present == 0  # scheduled session

    async def test_sql_streaks_match_python_streaks(self, db, env, factory, frozen_now):
        frozen_now(REPORT_NOW)
        students = await _scenario(factory, env)
        expected = await batch_streaks(db, students)
        got = await compute_streaks_batch(db)
        zero = {"current": 0, "longest": 0}
        for s in students:
            assert got.get(s.id, zero) == expected[s.id], s.id
        assert expected[env.s1.id] == {"current": 1, "longest": 1}  # WED not ok; the scheduled 03-16 never counts
        assert expected[students[3].id] == {"current": 1, "longest": 1}  # joiner: MON is before enrollment
        scoped = await compute_streaks_batch(db, faculty_id=env.other_faculty.id)
        assert scoped == {}


class TestScopes:
    @pytest.mark.parametrize("scope", ["school", "cohort"])
    async def test_batch_equals_single(self, db, env, factory, frozen_now, scope):
        """School-wide / cohort batches (no id list) give each student's single-student numbers and
        the same subject rows (a subject seen only before enrollment gets no row)."""
        frozen_now(REPORT_NOW)
        students = await _scenario(factory, env)
        kw = {} if scope == "school" else {"faculty_id": env.faculty.id, "semester": 1}
        overall = await compute_students_overall(db, **kw)
        by_subject = await compute_students_by_subject(db, **kw)
        for s in students:
            m = await compute_student_metrics(db, s.id)
            got = overall["students"][s.id]
            for k in ("percentage", "considered", "attended", "excused", "cancelled_sessions", "unrecorded",
                      "eligible", "band", "total_classes"):
                assert got[k] == m.overall[k], (s.id, k)
            assert [(r["subject_id"], r["considered"], r["attended"], r["excused"], r["cancelled_sessions"])
                    for r in by_subject["students"][s.id]] == \
                [(r["subject_id"], r["considered"], r["attended"], r["excused"], r["cancelled_sessions"])
                 for r in m.per_subject]


async def test_sql_streaks_match_python_on_long_patterns(db, env, factory, frozen_now):
    """Runs, resets and trailing runs over 9 class days (incl. a two-session day) agree with
    ``compute_streaks`` (via the per-row ``batch_streaks``)."""
    frozen_now(REPORT_NOW)
    days = [date(2026, 3, d) for d in (2, 3, 4, 5, 6, 9, 10, 11, 12)]
    patterns = {
        env.s1.id: "PPAPPPPAP",
        env.s2.id: "PPPPPPPPP",
        env.s3.id: "AAPPPLPPP",
    }
    sessions = [await _sess(factory, env, d) for d in days]
    extra = await _sess(factory, env, days[4], subject=env.subject2, start=time(11), end=time(12))
    by_code = {"P": "present", "A": "absent", "L": "late"}
    for sid, pattern in patterns.items():
        stu = next(s for s in env.students if s.id == sid)
        for sess, code in zip(sessions, pattern):
            await insert_record(factory, student=stu, session=sess, status=by_code[code])
    await insert_record(factory, student=env.s2, session=extra, status="absent")  # breaks s2 on day 5
    expected = await batch_streaks(db, env.students)
    got = await compute_streaks_batch(db)
    for s in env.students:
        assert got.get(s.id, {"current": 0, "longest": 0}) == expected[s.id], s.id
    assert expected[env.s2.id] == {"current": 4, "longest": 4}
    assert expected[env.s1.id] == {"current": 1, "longest": 4}


async def test_counts_by_student_equal_day_rows(db, env, factory, frozen_now):
    """The grouped per-student tallies (top performers, insights) count exactly the rows of
    ``countable_student_day_rows`` (held, countable, not excluded, after enrollment)."""
    from collections import Counter

    from app.services.accurate_attendance_calculator import countable_counts_by_student

    frozen_now(REPORT_NOW)
    await _scenario(factory, env)
    start, end, cut = TERM_START, REPORT_NOW.date(), WED
    expected = Counter((sid, d >= cut, st) for sid, d, st in await countable_student_day_rows(db, start, end))
    got = await countable_counts_by_student(db, start, end, split_at=cut)
    flat = Counter()
    for (sid, later), c in got.items():
        for st in ("present", "late", "absent"):
            if getattr(c, st):
                flat[(sid, later, st)] = getattr(c, st)
        assert c.excused == 0
    assert flat == expected and expected


async def test_subject_tallies_equal_joined_form(db, env, factory, frozen_now):
    """``subject_tallies`` (decomposed, no per-record join) == the straightforward joined queries."""
    from collections import defaultdict as dd

    from sqlalchemy import func, select

    from app.models import AttendanceRecord, ClassSession, SessionStatus, Student
    from app.services.accurate_attendance_calculator import _countable_filters, status_value, subject_tallies
    from app.services.attendance_metrics import COUNTABLE_STATUSES, Counts

    frozen_now(REPORT_NOW)
    await _scenario(factory, env)
    start, end = TERM_START, REPORT_NOW.date()
    expected_counts: dict = dd(Counts)
    for subj, rstatus, sstatus, n in (await db.execute(
        select(ClassSession.subject_id, AttendanceRecord.status, ClassSession.status, func.count())
        .join(ClassSession, ClassSession.id == AttendanceRecord.session_id)
        .join(Student, Student.id == AttendanceRecord.student_id)
        .where(*_countable_filters(start, end))
        .group_by(ClassSession.subject_id, AttendanceRecord.status, ClassSession.status)
    )).all():
        expected_counts[subj].add_record(status_value(rstatus), sstatus, int(n))
    expected_students = dict((await db.execute(
        select(ClassSession.subject_id, func.count(func.distinct(AttendanceRecord.student_id)))
        .join(ClassSession, ClassSession.id == AttendanceRecord.session_id)
        .join(Student, Student.id == AttendanceRecord.student_id)
        .where(*_countable_filters(start, end), ClassSession.status == SessionStatus.held.value,
               AttendanceRecord.status.in_(sorted(COUNTABLE_STATUSES)))
        .group_by(ClassSession.subject_id)
    )).all())
    got = await subject_tallies(db, start, end)
    assert expected_counts and expected_students
    for subj, c in expected_counts.items():
        t = got[subj].counts
        assert (t.present, t.late, t.absent, t.excused) == (c.present, c.late, c.absent, c.excused), subj
    for subj, t in got.items():
        assert t.students == expected_students.get(subj, 0), subj
        if subj not in expected_counts:
            assert (t.counts.present, t.counts.late, t.counts.absent, t.counts.excused) == (0, 0, 0, 0)
