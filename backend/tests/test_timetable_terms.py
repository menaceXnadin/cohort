"""Each term has its own timetable (DOMAIN_RULES §9)."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.models import ClassSchedule, User
from app.services.instructional_calendar import expected_sessions

pytestmark = pytest.mark.integration

IN_SPRING = datetime(2025, 3, 3, 9, 5)  # a Monday
IN_BREAK = datetime(2025, 7, 7, 9, 5)
IN_AUTUMN = datetime(2025, 10, 6, 9, 5)  # a Monday


@pytest.fixture
async def terms(db, factory):
    """Spring has two Monday classes; autumn starts empty."""
    class T:
        pass

    t = T()
    t.admin = await factory.admin()
    t.faculty = await factory.faculty()
    t.teacher, t.left = await factory.teacher(faculty=t.faculty), await factory.teacher(faculty=t.faculty)
    t.left_user_id = t.left.user.id
    t.subject = await factory.subject(faculty=t.faculty)
    t.student = await factory.student(faculty=t.faculty, semester=1, enrolled_on=date(2025, 1, 1))
    t.spring = await factory.term(start_date="2025-02-03", end_date="2025-06-27", academic_year=2025)
    t.autumn = await factory.term(start_date="2025-09-01", end_date="2026-01-16", academic_year=2026)
    t.nine = await factory.class_schedule(subject=t.subject, faculty=t.faculty, day_of_week="MONDAY", start_time="09:00",
                                          end_time="10:00", teacher=t.teacher, classroom="R1", term=t.spring)
    t.ten = await factory.class_schedule(subject=t.subject, faculty=t.faculty, day_of_week="MONDAY", start_time="10:00",
                                         end_time="11:00", teacher=t.left, term=t.spring)
    await db.commit()
    return t


async def _slots(db, term):
    return (await db.execute(select(ClassSchedule).where(ClassSchedule.term_id == term.id)
                             .order_by(ClassSchedule.start_time))).scalars().all()


async def test_a_slot_meets_only_in_its_own_term(db, terms):
    assert len(await expected_sessions(db, IN_SPRING.date(), faculty_id=terms.faculty.id)) == 2
    assert await expected_sessions(db, IN_AUTUMN.date(), faculty_id=terms.faculty.id) == []


async def test_list_and_create_default_to_the_timetable_in_use(client, terms, auth_headers, frozen_now):
    h = auth_headers(terms.admin)
    frozen_now(IN_SPRING)
    listed = (await client.get("/api/schedules", headers=h)).json()
    assert {(s["id"], s["term_id"], s["term_name"]) for s in listed} == {
        (s.id, terms.spring.id, terms.spring.semester_name) for s in (terms.nine, terms.ten)}
    assert (await client.get(f"/api/schedules?term_id={terms.autumn.id}", headers=h)).json() == []

    # Between terms the next one is in use. The same class, room, teacher and time are free there.
    frozen_now(IN_BREAK)
    slot = {"subject_id": terms.subject.id, "faculty_id": terms.faculty.id, "day_of_week": "monday", "semester": 1,
            "start_time": "09:00", "end_time": "10:00", "classroom": "R1", "teacher_id": terms.teacher.id}
    made = await client.post("/api/schedules", json=slot, headers=h)
    assert made.status_code == 200, made.text
    assert (made.json()["term_id"], made.json()["academic_year"]) == (terms.autumn.id, 2026)
    assert (await client.post("/api/schedules", json=slot, headers=h)).status_code == 409

    ended = await client.post("/api/schedules", json={**slot, "term_id": terms.spring.id}, headers=h)
    assert ended.status_code == 400 and "has ended" in ended.json()["detail"]
    assert (await client.post("/api/schedules", json={**slot, "term_id": 999999}, headers=h)).status_code == 404


async def test_term_list_says_which_timetable_is_in_use(client, terms, auth_headers, frozen_now):
    frozen_now(IN_BREAK)
    listed = (await client.get("/api/admin/semester-config/", headers=auth_headers(terms.admin))).json()
    assert {t["id"]: (t["timetable_slots"], t["timetable_in_use"]) for t in listed} == {
        terms.spring.id: (2, False), terms.autumn.id: (0, True)}


async def test_readiness_says_what_is_missing_before_classes_stop(client, db, factory, terms, auth_headers, frozen_now):
    h = auth_headers(terms.admin)

    async def missing(now):
        frozen_now(now)
        res = await client.get("/api/admin/semester-config/readiness", headers=h)
        assert res.status_code == 200, res.text
        return [(i["issue"], i["term"] and i["term"]["id"], i["days"]) for i in res.json()["items"]]

    # Autumn (from 1 September) has no classes: said from 30 days before it starts until it gets some.
    assert await missing(datetime(2025, 8, 1, 9)) == []
    assert await missing(datetime(2025, 8, 2, 9)) == [("no_timetable", terms.autumn.id, 30)]
    assert await missing(datetime(2025, 9, 3, 9)) == [("no_timetable", terms.autumn.id, -2)]
    slot = await factory.class_schedule(subject=terms.subject, faculty=terms.faculty, day_of_week="MONDAY",
                                        start_time="09:00", end_time="10:00", term=terms.autumn, is_active=False)
    await db.commit()
    assert await missing(datetime(2025, 9, 3, 9)) == [("no_timetable", terms.autumn.id, -2)]
    (await db.get(ClassSchedule, slot.id)).is_active = True
    await db.commit()
    assert await missing(datetime(2025, 9, 3, 9)) == []

    # Nothing follows autumn, which ends on 16 January.
    assert await missing(datetime(2025, 12, 16, 9)) == []
    assert await missing(datetime(2025, 12, 17, 9)) == [("no_term", terms.autumn.id, 30)]
    assert await missing(datetime(2026, 1, 20, 9)) == [("no_term", terms.autumn.id, -4)]

    # An inactive term doesn't count; an active one with no classes is the next thing to fix.
    await factory.term(start_date="2026-02-02", end_date="2026-06-26", is_active=False)
    await db.commit()
    assert await missing(datetime(2026, 1, 20, 9)) == [("no_term", terms.autumn.id, -4)]
    spring = await factory.term(start_date="2026-02-02", end_date="2026-06-26")
    await db.commit()
    assert await missing(datetime(2026, 1, 20, 9)) == [("no_timetable", spring.id, 13)]


async def test_readiness_names_the_faculties_a_timetable_leaves_out(client, db, factory, terms, auth_headers, frozen_now):
    frozen_now(datetime(2025, 8, 20, 9))
    h = auth_headers(terms.admin)
    await factory.faculty(name="Empty")  # no students, so nothing to set up
    removed, law = await factory.faculty(name="Removed"), await factory.faculty(name="Law")
    gone = await factory.student(faculty=removed, semester=1, enrolled_on=date(2025, 1, 1))
    (await db.get(User, gone.user.id)).is_active = False
    await factory.student(faculty=law, semester=1, enrolled_on=date(2025, 1, 1))
    await factory.class_schedule(subject=terms.subject, faculty=terms.faculty, day_of_week="MONDAY",
                                 start_time="09:00", end_time="10:00", term=terms.autumn)
    await db.commit()

    async def items():
        return (await client.get("/api/admin/semester-config/readiness", headers=h)).json()["items"]

    [item] = await items()
    assert (item["issue"], item["term"]["id"], item["days"]) == ("faculties_without_timetable", terms.autumn.id, 12)
    assert (item["faculty_count"], item["faculty_names"]) == (1, ["Law"])

    await factory.class_schedule(subject=terms.subject, faculty=law, day_of_week="MONDAY",
                                 start_time="09:00", end_time="10:00", term=terms.autumn)
    await db.commit()
    assert await items() == []


async def test_readiness_without_any_term_and_for_admins_only(client, factory, auth_headers):
    url = "/api/admin/semester-config/readiness"
    assert (await client.get(url, headers=auth_headers(await factory.admin()))).json() == {
        "items": [{"issue": "no_term", "term": None, "days": None}]}
    assert (await client.get(url, headers=auth_headers(await factory.teacher()))).status_code == 403


async def test_create_without_any_term_is_refused(client, factory, auth_headers):
    subject = await factory.subject()
    res = await client.post("/api/schedules", headers=auth_headers(await factory.admin()), json={
        "subject_id": subject.id, "faculty_id": subject.faculty_id, "day_of_week": "monday", "semester": 1,
        "start_time": "09:00", "end_time": "10:00"})
    assert res.status_code == 400 and "Create a term" in res.json()["detail"]


async def test_copy_fills_the_next_term_once(client, db, factory, terms, auth_headers, frozen_now):
    frozen_now(IN_BREAK)
    h = auth_headers(terms.admin)
    await factory.class_schedule(subject=terms.subject, faculty=terms.faculty, day_of_week="TUESDAY",
                                 is_active=False, term=terms.spring)
    (await db.get(User, terms.left_user_id)).is_active = False
    await db.commit()
    body = {"from_term_id": terms.spring.id, "to_term_id": terms.autumn.id}
    res = await client.post("/api/schedules/copy", json=body, headers=h)
    assert res.status_code == 200, res.text
    assert res.json() == {**body, "found": 2, "copied": 2, "copied_without_teacher": 1, "skipped": 0, "skipped_slots": []}
    nine, ten = await _slots(db, terms.autumn)
    assert (nine.teacher_id, nine.classroom, nine.academic_year) == (terms.teacher.id, "R1", 2026)
    assert (ten.teacher_id, ten.instructor_name) == (None, None)  # their account is deactivated

    again = (await client.post("/api/schedules/copy", json=body, headers=h)).json()
    assert (again["copied"], again["skipped"]) == (0, 2)
    assert {(s["schedule_id"], s["clash"]) for s in again["skipped_slots"]} == {
        (terms.nine.id, "class"), (terms.ten.id, "class")}
    assert len(await _slots(db, terms.spring)) == 3
    assert len(await expected_sessions(db, IN_AUTUMN.date(), faculty_id=terms.faculty.id)) == 2


async def test_copy_can_be_narrowed_and_skips_clashes(client, db, factory, terms, auth_headers, frozen_now):
    frozen_now(IN_BREAK)
    h = auth_headers(terms.admin)
    other = await factory.faculty()
    # Another faculty already has room R1 at an overlapping time, and an inactive row holds 10:00.
    await factory.class_schedule(subject=await factory.subject(faculty=other), faculty=other, day_of_week="MONDAY",
                                 start_time="09:30", end_time="10:30", classroom=" r1", term=terms.autumn)
    await factory.class_schedule(subject=terms.subject, faculty=terms.faculty, day_of_week="MONDAY",
                                 start_time="10:00", end_time="11:00", is_active=False, term=terms.autumn)
    await db.commit()
    body = {"from_term_id": terms.spring.id, "to_term_id": terms.autumn.id}
    for narrowed in ({"faculty_id": other.id}, {"semester": 2}):
        assert (await client.post("/api/schedules/copy", json={**body, **narrowed}, headers=h)).json()["found"] == 0
    res = (await client.post("/api/schedules/copy", json=body, headers=h)).json()
    assert res["copied"] == 0
    assert {(s["schedule_id"], s["clash"]) for s in res["skipped_slots"]} == {
        (terms.nine.id, "classroom"), (terms.ten.id, "class")}


async def test_copy_without_teachers(client, db, terms, auth_headers, frozen_now):
    frozen_now(IN_BREAK)
    res = await client.post("/api/schedules/copy", headers=auth_headers(terms.admin), json={
        "from_term_id": terms.spring.id, "to_term_id": terms.autumn.id, "include_teachers": False})
    assert res.json()["copied_without_teacher"] == 2
    assert {(s.teacher_id, s.instructor_name) for s in await _slots(db, terms.autumn)} == {(None, None)}


async def test_copy_refusals(client, factory, terms, auth_headers, frozen_now):
    frozen_now(IN_AUTUMN)
    h = auth_headers(terms.admin)
    spring, autumn = terms.spring.id, terms.autumn.id
    for source, target, status in ((spring, spring, 400), (autumn, spring, 400), (999999, autumn, 404), (spring, 999999, 404)):
        res = await client.post("/api/schedules/copy", json={"from_term_id": source, "to_term_id": target}, headers=h)
        assert res.status_code == status, (source, target, res.text)
    limited = auth_headers(await factory.admin(permissions=["manage_students"]))
    assert (await client.post("/api/schedules/copy", json={"from_term_id": spring, "to_term_id": autumn},
                              headers=limited)).status_code == 403


async def test_teacher_access_follows_the_timetable_in_use(client, terms, auth_headers, frozen_now):
    h = auth_headers(terms.teacher)
    student = f"/api/students/{terms.student.id}"
    frozen_now(IN_SPRING)
    assert len((await client.get("/api/teacher/schedule", headers=h)).json()) == 1
    assert (await client.get(student, headers=h)).status_code == 200

    # During the break the teacher can still finish last term's registers.
    frozen_now(IN_BREAK)
    assert len((await client.get("/api/teacher/attendance/my-classes", headers=h)).json()) == 1

    frozen_now(IN_AUTUMN)
    assert (await client.get("/api/teacher/schedule", headers=h)).json() == []
    assert (await client.get("/api/teacher/attendance/my-classes", headers=h)).json() == []
    assert (await client.get(student, headers=h)).status_code == 403
