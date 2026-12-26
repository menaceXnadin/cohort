"""Importing teachers from a CSV file (DOMAIN_RULES §3d). What it shares with students is in test_student_import."""
from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import text

from app.services import email_outbox
from tests.test_email import _text, mail  # noqa: F401

pytestmark = pytest.mark.integration

HEAD = "Name,Email,Teacher ID,Faculty,Department,Phone,Office\n"


@pytest.fixture
async def imp(client, db, factory, frozen_now, auth_headers):
    class I:
        pass

    i = I()
    frozen_now(datetime(2026, 9, 1, 10))
    i.faculty = await factory.faculty(name="Computer Science", code="CSCI")
    i.admin = auth_headers(await factory.admin())
    await db.commit()

    async def check(rows, head=HEAD, headers=None):
        return await client.post("/api/teachers/import/check", headers=headers or i.admin, json={"csv": head + rows})

    async def run(rows, expected, headers=None):
        return await client.post("/api/teachers/import", headers=headers or i.admin, json={"csv": HEAD + rows, "expected": expected})

    i.check, i.run = check, run
    return i


async def teachers(db):
    rows = await db.execute(text("SELECT t.teacher_id, u.full_name, u.email, t.name, t.faculty_id, t.department, t.phone_number, "
                                 "t.office_location, u.role FROM teachers t JOIN users u ON u.id = t.user_id ORDER BY t.teacher_id"))
    return [tuple(r) for r in rows]


async def test_import_creates_teachers_who_set_their_own_password(client, db, imp):
    rows = "Maya Rai,Maya@Example.com,,csci,Networks,9800000001,B-304\n\"Lama, Bimal\",bimal@example.com,TCHR2026001,,,,\n"
    checked = (await imp.check(rows)).json()
    assert (checked["ready"], checked["existing"], checked["problem_count"]) == (2, 0, 0)
    assert checked["faculties"] == [{"faculty": "Computer Science", "teachers": 1}, {"faculty": None, "teachers": 1}]
    assert await teachers(db) == []

    res = (await imp.run(rows, 2)).json()
    assert res["created"] == 2
    assert await teachers(db) == [
        ("TCHR2026001", "Lama, Bimal", "bimal@example.com", "Lama, Bimal", None, None, None, None, "faculty"),
        ("TCHR2026002", "Maya Rai", "maya@example.com", "Maya Rai", imp.faculty.id, "Networks", "9800000001", "B-304", "faculty")]

    token = res["accounts"][0]["setup_url"].split("token=")[1]
    assert (await client.post("/api/auth/reset-password", json={"token": token, "new_password": "my-first-pass"})).status_code == 200
    signed_in = await client.post("/api/auth/login", json={"email": "maya@example.com", "password": "my-first-pass"})
    assert signed_in.status_code == 200
    me = await client.get("/api/teachers/me", headers={"Authorization": f"Bearer {signed_in.json()['access_token']}"})
    assert me.json()["teacher_id"] == "TCHR2026002"

    # The same file with one more teacher adds only that one, with the next free number
    more = rows + "Chandra KC,chandra@example.com,,,,,\n"
    assert {k: v for k, v in (await imp.check(more)).json().items() if k in ("ready", "existing")} == {"ready": 1, "existing": 2}
    assert (await imp.run(more, 1)).json()["accounts"][0]["teacher_id"] == "TCHR2026003"
    again = await imp.run(more, 1)
    assert (again.status_code, again.json()["detail"]["code"]) == (409, "teachers_changed")
    assert (await imp.run(more, 0)).json()["detail"]["code"] == "nothing_to_import"


async def test_new_teachers_get_their_link_by_email(db, imp, mail):  # noqa: F811
    await imp.run("Maya Rai,maya@example.com,,,,,\n", 1)
    assert await email_outbox.send_due(db) == 1
    [message] = mail.sent
    assert message["To"] == "Maya Rai <maya@example.com>" and "the registers of your classes" in _text(message)


async def test_problems_are_listed_by_line_and_nothing_is_imported(db, factory, imp):
    taken, student = await factory.teacher(teacher_id="OLD1"), await factory.student(faculty=imp.faculty)
    await db.commit()
    emails = dict((await db.execute(text("SELECT id, lower(email) FROM users"))).tuples().all())
    theirs = emails[taken.user_id]
    rows = ("Good,good@example.com,,,,,\n"
            ",not-an-email,,History,,,\n"
            "Phone,phone@example.com,#1,,,abc,\n"
            "Twice,GOOD@example.com,,,,,\n"
            "New,new@example.com,old1,,,,\n"
            f"Student,{emails[student.user_id]},,,,,\n"
            f"Other,{theirs},NEW9,,,,\n"
            "Comma,comma@example.com,,,,,1,2\n")
    assert [(p["line"], p["message"]) for p in (await imp.check(rows)).json()["problems"]] == [
        (3, "full_name is empty."), (3, "not-an-email is not a valid email address."), (3, "There is no faculty named History."),
        (4, "teacher_id can have letters, digits, spaces and . _ / - (at most 50)."), (4, "phone_number is not a phone number: abc."),
        (5, "Email good@example.com is also on line 2."),
        (6, f"Teacher ID old1 already belongs to {theirs}."),
        (7, f"{emails[student.user_id]} already has an account that isn't a teacher's."),
        (8, f"{theirs} already has the teacher ID OLD1."),
        (9, "This row has more cells than there are columns. Put values with a comma in quotes.")]
    res = await imp.run(rows, 1)
    assert (res.status_code, res.json()["detail"]["code"]) == (422, "file_has_problems")
    assert len(await teachers(db)) == 1


async def test_a_missing_column(imp):
    res = await imp.check("A,CSCI\n", "Name,Faculty\n")
    assert res.status_code == 422 and "Missing: email" in res.json()["detail"]["message"]


async def test_import_needs_the_permission(factory, imp, auth_headers):
    row = "Maya,maya@example.com,,,,,\n"
    for person in (await factory.admin(permissions=["manage_students"]), await factory.teacher()):
        assert (await imp.check(row, headers=auth_headers(person))).status_code == 403
        assert (await imp.run(row, 1, headers=auth_headers(person))).status_code == 403


async def test_more_than_999_teachers_in_a_year(client, imp):
    rows = "".join(f"Teacher {i},t{i}@example.com,,,,,\n" for i in range(1005))
    assert (await imp.run(rows, 1005)).json()["created"] == 1005
    # One added by hand afterwards still gets the next number.
    res = await client.post("/api/teachers/", headers=imp.admin,
                            json={"name": "One More", "user": {"email": "more@example.com", "full_name": "One More"}})
    assert (res.status_code, res.json().get("teacher_id")) == (201, "TCHR20261006")

    # The Teachers page shows all of them, a page at a time.
    last = (await client.get("/api/teachers/list", headers=imp.admin, params={"skip": 1000, "limit": 50})).json()
    assert (last["total"], len(last["items"])) == (1006, 6)
