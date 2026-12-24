"""Promoting a faculty: classes move up, the last one graduates, some repeat (DOMAIN_RULES §3b)."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import func, select

from app.models import AuditLog, Student
from app.services.class_sessions import roster_conditions
from app.models import User

pytestmark = pytest.mark.integration

ENROLLED = date(2025, 1, 1)
TODAY = datetime(2027, 2, 3, 9, 0)  # outside every seeded or created term


@pytest.fixture
async def school(factory, frozen_now):
    frozen_now(TODAY)
    faculty = await factory.faculty(duration_semesters=3)
    make = lambda sem, **kw: factory.student(faculty=faculty, semester=sem, enrolled_on=ENROLLED, **kw)  # noqa: E731
    return faculty, {"one": await make(1), "repeats": await make(1), "two": await make(2), "last": await make(3),
                     "left": await make(1, is_active=False)}


async def _row(db, student):
    return (await db.execute(select(Student).where(Student.id == student.id)
                             .execution_options(populate_existing=True))).scalars().one()


async def _in_class(db, faculty, semester, day):
    return set((await db.execute(select(Student.id).join(User, User.id == Student.user_id)
                                 .where(*roster_conditions(faculty.id, semester, day)))).scalars())


async def test_promotion(client, factory, db, auth_headers, school):
    faculty, s = school
    h = auth_headers(await factory.admin(permissions=["manage_students"]))
    url = f"/api/promotions/{faculty.id}"

    plan = (await client.get(url, headers=h)).json()
    assert [(c["semester"], c["to_semester"], c["students"]) for c in plan["classes"]] == [(1, 2, 2), (2, 3, 1), (3, None, 1)]
    assert plan["total_students"] == 4 and plan["warnings"] == []
    listed = (await client.get(f"{url}/students?semester=1&search={s['one'].student_id}", headers=h)).json()
    assert listed == {"total": 1, "students": [{"id": s["one"].id, "student_id": s["one"].student_id, "name": s["one"].name}]}

    body = {"repeating_student_ids": [s["repeats"].id], "expected_students": 4}
    res = await client.post(url, headers=h, json=body)
    assert res.status_code == 200, res.text
    assert res.json() == {"promoted": 2, "graduated": 1, "repeating": 1}

    assert [(await _row(db, s[k])).semester for k in ("one", "repeats", "two", "last", "left")] == [2, 1, 3, 3, 1]
    assert (await _row(db, s["two"])).year == 2
    assert (await _row(db, s["last"])).graduated_on == TODAY.date()
    yesterday, today = date(2027, 2, 2), date(2027, 2, 3)
    assert await _in_class(db, faculty, 3, yesterday) == {s["last"].id}
    assert await _in_class(db, faculty, 3, today) == {s["two"].id}
    assert await _in_class(db, faculty, 1, yesterday) == {s["one"].id, s["repeats"].id}
    assert (await db.execute(select(func.count(AuditLog.id)).where(AuditLog.entity_type == "student"))).scalar() == 3

    # A second click must not promote everybody again.
    again = await client.post(url, headers=h, json={**body, "expected_students": 3})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "confirm_promotion"
    assert [w["code"] for w in again.json()["detail"]["details"]["warnings"]] == ["recently_promoted"]


async def test_graduate_keeps_the_login_and_can_come_back(client, factory, db, auth_headers, school):
    faculty, s = school
    h = auth_headers(await factory.admin())
    await client.post(f"/api/promotions/{faculty.id}", headers=h, json={"expected_students": 4})
    me = auth_headers(s["last"])
    assert (await client.get(f"/api/students/{s['last'].id}", headers=me)).status_code == 200
    today = (await client.get("/api/schedules/student/today?envelope=true", headers=me)).json()
    assert today["items"] == [] and today["day_status"] == "no_cohort"
    periods = (await client.get(f"/api/students/{s['last'].id}/class-history", headers=me)).json()["periods"]
    assert (periods[0]["end_date"], periods[0]["reason"]) == ("2027-02-02", "graduated")

    res = await client.put(f"/api/students/{s['last'].id}", headers=h, json={"graduated_on": None})
    assert res.status_code == 200 and (await _row(db, s["last"])).graduated_on is None


async def test_promotion_refusals(client, factory, db, auth_headers, school):
    faculty, s = school
    h = auth_headers(await factory.admin())
    url = f"/api/promotions/{faculty.id}"
    assert (await client.post(url, headers=h, json={"expected_students": 9})).json()["detail"]["code"] == "students_changed"
    outsider = await factory.student()
    res = await client.post(url, headers=h, json={"expected_students": 4, "repeating_student_ids": [outsider.id]})
    assert res.status_code == 400 and res.json()["detail"]["code"] == "unknown_students"
    await factory.term(start_date=date(2027, 1, 20), end_date=date(2027, 6, 1))
    res = await client.post(url, headers=h, json={"expected_students": 4})
    assert res.status_code == 409 and res.json()["detail"]["details"]["warnings"][0]["code"] == "term_in_progress"
    assert (await _row(db, s["one"])).semester == 1
    res = await client.post(url, headers=h, json={"expected_students": 4, "accepted_warnings": ["term_in_progress"]})
    assert res.status_code == 200
    viewer = auth_headers(await factory.admin(permissions=[]))
    assert (await client.get(url, headers=viewer)).status_code == 200
    assert (await client.post(url, headers=viewer, json={"expected_students": 4})).status_code == 403
    assert (await client.get(url, headers=auth_headers(s["one"]))).status_code == 403


async def test_faculty_length(client, factory, auth_headers):
    faculty = await factory.faculty()
    h = auth_headers(await factory.admin())
    res = await client.patch(f"/api/faculties/{faculty.id}", headers=h, json={"duration_semesters": 6})
    assert res.status_code == 200 and res.json()["duration_semesters"] == 6
    assert (await client.patch(f"/api/faculties/{faculty.id}", headers=h, json={"duration_semesters": 9})).status_code == 422
