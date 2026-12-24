"""A student who changes class keeps counting in the old one up to that day (DOMAIN_RULES §3a)."""
from __future__ import annotations

from datetime import date, time

import pytest
from sqlalchemy import select

from app.models import Student, StudentCohortPeriod
from app.services import cohort_history
from app.services.attendance_metrics import (
    compute_cohort_subject_metrics,
    compute_student_day_statuses,
    compute_student_metrics,
    compute_students_overall,
)
from app.services.auto_absent_service import auto_absent_service
from app.services.class_sessions import list_unrecorded_sessions, materialize_sessions, session_roster_ids

from .conftest import FRI, MON, NEXT_MON, TUE, WED, at, get_session, insert_record, insert_session, records_for

pytestmark = pytest.mark.integration


async def _move(db, student, *, semester, on, faculty=None):
    row = (await db.execute(select(Student).where(Student.id == student.id)
                            .execution_options(populate_existing=True))).scalars().one()
    cohort_history.move_student(db, row, faculty_id=faculty.id if faculty else row.faculty_id, semester=semester,
                                on=on, actor_id=None)
    await db.flush()


async def _periods(db, student):
    return [(p.faculty_id, p.semester, p.start_date, p.end_date) for p in (await db.execute(
        select(StudentCohortPeriod).where(StudentCohortPeriod.student_id == student.id)
        .order_by(StudentCohortPeriod.start_date))).scalars()]


async def _sess(factory, env, d, *, semester=1, status="held", **kw):
    return await insert_session(factory, subject=env.subject, faculty=env.faculty, session_date=d, semester=semester,
                                status=status, teacher=env.teacher, term=env.term, **kw)


async def test_class_list_follows_the_date(db, env, factory):
    old = await _sess(factory, env, MON)
    after = await _sess(factory, env, WED)
    new_before = await _sess(factory, env, MON, semester=2)
    new_after = await _sess(factory, env, WED, semester=2)
    await _move(db, env.s1, semester=2, on=WED)

    async def has(session):
        return env.s1.id in await session_roster_ids(db, await get_session(db, session.id))

    assert await has(old) and await has(new_after)
    assert not await has(after) and not await has(new_before)


async def test_same_day_changes_leave_no_empty_period(db, env):
    await _move(db, env.s1, semester=2, on=WED)
    await _move(db, env.s1, semester=3, on=WED)
    assert [(s, end) for _, s, _, end in await _periods(db, env.s1)] == [(1, TUE)]
    await _move(db, env.s1, semester=1, on=FRI)
    assert [(s, start) for _, s, start, _ in await _periods(db, env.s1)][1:] == [(3, WED)]


async def test_finalizer_still_marks_the_old_class(db, env, factory, frozen_now):
    held = await _sess(factory, env, MON)
    later = await _sess(factory, env, WED)
    for s in (held, later):
        await insert_record(factory, student=env.s2, session=s)
    await _move(db, env.s1, semester=2, on=TUE)
    frozen_now(at(WED, 12))
    await auto_absent_service.run(db)
    assert env.s1.id in {r["student_id"] for r in await records_for(db, held.id)}
    assert env.s1.id not in {r["student_id"] for r in await records_for(db, later.id)}


async def test_whole_class_moved_sessions_stay_unrecorded(db, env, factory, frozen_now):
    """After everybody moved on, the class's unrecorded sessions must not disappear, and missed
    ones are still created for the days it had students."""
    frozen_now(at(NEXT_MON, 12))
    monday = await _sess(factory, env, MON, status="scheduled", start=time(13), end=time(14))
    for s in (env.s1, env.s2, env.s3):
        await _move(db, s, semester=5, on=TUE)
    listed = {s["session_id"] for s in await list_unrecorded_sessions(db)}
    assert monday.id in listed
    result = await materialize_sessions(db, MON, WED, faculty_id=env.faculty.id, semester=1, skip_empty_cohorts=True)
    assert result.created == 1 and result.skipped_empty_cohort == 1  # Monday's 09:00 class; not Wednesday's


async def test_metrics_split_between_the_classes(db, env, factory, frozen_now):
    frozen_now(at(date(2026, 3, 20), 12))
    await _sess(factory, env, MON, status="scheduled")  # counts: was in the class
    await _sess(factory, env, NEXT_MON, status="scheduled")  # doesn't: had left
    await _sess(factory, env, MON, semester=2, status="scheduled")  # doesn't: not there yet
    await _sess(factory, env, NEXT_MON, semester=2, status="scheduled")  # counts
    await _move(db, env.s1, semester=2, on=FRI)

    assert (await compute_student_metrics(db, env.s1.id)).overall["unrecorded"] == 2
    overall = await compute_students_overall(db, student_ids=[env.s1.id])
    assert overall["students"][env.s1.id]["unrecorded"] == 2
    days = {d["date"]: d for d in await compute_student_day_statuses(db, env.s1.id, MON, NEXT_MON)}
    assert len(days[MON.isoformat()]["sessions"]) == 1 and days[MON.isoformat()]["status"] == "unrecorded"
    assert len(days[NEXT_MON.isoformat()]["sessions"]) == 1


async def test_finished_term_shows_the_class_as_it_was(db, env, factory, frozen_now):
    held = await _sess(factory, env, MON)
    await insert_record(factory, student=env.s1, session=held)
    await _move(db, env.s1, semester=2, on=date(2026, 6, 10))  # after the term
    newcomer = await factory.student(faculty=env.faculty, semester=1, enrolled_on=date(2026, 6, 10))
    frozen_now(at(date(2026, 6, 20), 12))
    result = await compute_cohort_subject_metrics(db, env.subject.id, env.faculty.id, 1)
    by_id = {s["student_id"]: s for s in result["students"]}
    assert by_id[env.s1.id]["percentage"] == 100.0
    assert newcomer.id not in by_id


async def test_enrolment_date_correction_moves_the_first_period(db, env):
    await _move(db, env.s1, semester=2, on=TUE)
    await _move(db, env.s1, semester=3, on=WED)
    await cohort_history.move_first_start(db, env.s1.id, date(2026, 1, 10))
    assert [start for _, _, start, _ in await _periods(db, env.s1)] == [date(2026, 1, 10), TUE]
