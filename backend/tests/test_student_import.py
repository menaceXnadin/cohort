"""Importing students from a CSV file (DOMAIN_RULES §3c)."""
from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import text

from app.services import email_outbox
from tests.test_email import _text, mail  # noqa: F401

pytestmark = pytest.mark.integration

HEAD = "Full Name,Email,Faculty,Semester,Student ID,Batch,Phone\n"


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
        return await client.post("/api/students/import/check", headers=headers or i.admin, json={"csv": head + rows})

    async def run(rows, expected, head=HEAD, headers=None):
        return await client.post("/api/students/import", headers=headers or i.admin, json={"csv": head + rows, "expected": expected})

    async def problems(rows, head=HEAD):
        return [(p["line"], p["message"]) for p in (await check(rows, head)).json()["problems"]]

    i.check, i.run, i.problems = check, run, problems
    return i


async def students(db):
    rows = await db.execute(text("SELECT s.student_id, u.full_name, u.email, s.name, s.semester, s.year, s.batch, s.phone_number, u.role "
                                 "FROM students s JOIN users u ON u.id = s.user_id ORDER BY s.student_id"))
    return [tuple(r) for r in rows]


async def test_import_creates_students_who_set_their_own_password(client, db, imp):
    rows = "Asha Rai,Asha@Example.com,computer science,3,,,9800000001\n\n\"Lama, Bimal\",bimal@example.com,CSCI,1,CSCI2026007,2025,\n"
    checked = (await imp.check(rows)).json()
    assert (checked["ready"], checked["existing"], checked["problem_count"]) == (2, 0, 0)
    assert checked["classes"] == [{"faculty": "Computer Science", "semester": 1, "students": 1},
                                  {"faculty": "Computer Science", "semester": 3, "students": 1}]
    assert await students(db) == []

    res = (await imp.run(rows, 2)).json()
    assert res["created"] == 2
    assert await students(db) == [
        ("CSCI2026001", "Asha Rai", "asha@example.com", "Asha Rai", 3, 2, 2026, "9800000001", "student"),
        ("CSCI2026007", "Lama, Bimal", "bimal@example.com", "Lama, Bimal", 1, 1, 2025, None, "student")]
    # Set-up links aren't requests an admin has to answer
    assert (await client.get("/api/auth/admin/reset-requests", headers=imp.admin)).json()["requests"] == []

    async def login(password):
        return (await client.post("/api/auth/login", json={"email": "asha@example.com", "password": password})).status_code

    assert await login("anything-else") == 401
    token = res["accounts"][0]["setup_url"].split("token=")[1]
    assert (await client.post("/api/auth/reset-password", json={"token": token, "new_password": "my-first-pass"})).status_code == 200
    assert await login("my-first-pass") == 200
    assert (await client.post("/api/auth/reset-password", json={"token": token, "new_password": "again-again"})).status_code == 400

    # The same file with one more student adds only that one, with the next free number
    more = rows + "Chandra KC,chandra@example.com,CSCI,1,,,\n"
    assert {k: v for k, v in (await imp.check(more)).json().items() if k in ("ready", "existing")} == {"ready": 1, "existing": 2}
    assert (await imp.run(more, 1)).json()["accounts"][0]["student_id"] == "CSCI2026008"
    assert (await imp.run(more, 1)).status_code == 409


async def test_new_students_get_their_link_by_email(client, db, imp, mail):  # noqa: F811
    res = (await imp.run("Asha Rai,asha@example.com,CSCI,3,,,\nBimal Lama,bimal@example.com,CSCI,1,,,\n", 2)).json()
    # Bimal gets his link from the office before the mail goes out, so he needs none.
    office = res["accounts"][1]["setup_url"].split("token=")[1]
    assert (await client.post("/api/auth/reset-password", json={"token": office, "new_password": "my-first-pass"})).status_code == 200
    await email_outbox.send_due(db)
    sent = {m["To"]: _text(m) for m in mail.sent if m["Subject"] == "Your new account"}
    assert list(sent) == ["Asha Rai <asha@example.com>"]
    raw = sent["Asha Rai <asha@example.com>"].split("token=")[1].split()[0]
    assert raw not in res["accounts"][0]["setup_url"]  # never stored, so it is another one; both work until one is used
    assert (await client.post("/api/auth/reset-password", json={"token": raw, "new_password": "my-first-pass"})).status_code == 200
    asha = res["accounts"][0]["setup_url"].split("token=")[1]
    assert (await client.post("/api/auth/reset-password", json={"token": asha, "new_password": "another-pass"})).status_code == 400


async def test_a_lost_setup_link_can_be_asked_for_and_replaced(client, imp):
    row = "Asha,asha@example.com,CSCI,1,,,\n"
    old = (await imp.run(row, 1)).json()["accounts"][0]["setup_url"].split("token=")[1]
    await client.post("/api/auth/forgot-password", json={"email": "asha@example.com"})
    assert len((await client.get("/api/auth/admin/reset-requests", headers=imp.admin)).json()["requests"]) == 1
    res = await client.post("/api/auth/admin/generate-reset-link", headers=imp.admin, json={"email": "asha@example.com"})
    assert (await client.post("/api/auth/reset-password", json={"token": old, "new_password": "from-old-link"})).status_code == 400
    ok = await client.post("/api/auth/reset-password", json={"token": res.json()["reset_token"], "new_password": "from-new-link"})
    assert ok.status_code == 200


async def test_problems_are_listed_by_line_and_nothing_is_imported(client, db, factory, imp):
    taken = await factory.student(faculty=imp.faculty, semester=1, student_id="OLD1")
    teacher = await factory.teacher(faculty=imp.faculty)
    await db.commit()
    emails = dict((await db.execute(text("SELECT id, email FROM users"))).tuples().all())
    rows = ("Good,good@example.com,CSCI,1,,,\n"
            ",not-an-email,History,1,,,\n"
            "Late,late@example.com,CSCI,9,,20,9.8E+09\n"
            "Twice,GOOD@example.com,CSCI,1,,,\n"
            "New,new@example.com,CSCI,1,old1,,\n"
            f"Teacher,{emails[teacher.user_id]},CSCI,1,,,\n"
            f"Other,{emails[taken.user_id]},CSCI,1,NEW9,,\n"
            "Comma,comma@example.com,CSCI,1,,,1,2\n")
    assert await imp.problems(rows) == [
        (3, "full_name is empty."), (3, "not-an-email is not a valid email address."), (3, "There is no faculty named History."),
        (4, "semester must be a number from 1 to 8."), (4, "batch must be a year, such as 2026."),
        (4, "phone_number is not a phone number: 9.8E+09."),
        (5, "Email good@example.com is also on line 2."),
        (6, f"Student ID old1 already belongs to {emails[taken.user_id].lower()}."),
        (7, f"{emails[teacher.user_id].lower()} already has an account that isn't a student's."),
        (8, f"{emails[taken.user_id].lower()} already has the student ID OLD1."),
        (9, "This row has more cells than there are columns. Put values with a comma in quotes.")]
    res = await imp.run(rows, 1)
    assert (res.status_code, res.json()["detail"]["code"]) == (422, "file_has_problems")
    assert len(await students(db)) == 1


@pytest.mark.parametrize("head, rows, message", [
    ("", "", None),
    ("Name,Email\n", "A,a@example.com\n", "Missing: faculty, semester"),
    ("Name,Full name,Email,Faculty,Semester\n", "A,A,a@example.com,CSCI,1\n", "more than one column for full_name"),
    (HEAD, "", "no students"),
    (HEAD, "Ash\ufffd,a@example.com,CSCI,1\n", "CSV UTF-8"),
    (HEAD, "A,a@example.com,CSCI,1,,,\n" * 5001, "at most 5000"),
], ids=["empty", "missing", "twice", "no_rows", "encoding", "too_many"])
async def test_unreadable_files(imp, head, rows, message):
    res = await imp.check(rows, head)
    assert res.status_code == 422
    assert message is None or message in res.json()["detail"]["message"]


async def test_semicolons_and_extra_columns(imp):
    res = (await imp.check("Asha;asha@example.com;CSCI;2;red\n", "\ufeffName;Email;Faculty;Semester;House\n")).json()
    assert (res["ready"], res["ignored_columns"]) == (1, ["House"])


async def test_import_needs_the_permission(factory, imp, auth_headers):
    other = auth_headers(await factory.admin(permissions=["manage_teachers"]))
    row = "Asha,asha@example.com,CSCI,1,,,\n"
    assert (await imp.check(row, headers=other)).status_code == 403
    assert (await imp.run(row, 1, headers=other)).status_code == 403


async def test_a_full_file_is_imported(db, imp):
    rows = "".join(f"Student {i},s{i}@example.com,CSCI,{i % 8 + 1},,,\n" for i in range(5000))
    assert (await imp.check(rows)).json()["ready"] == 5000
    assert (await imp.run(rows, 5000)).json()["created"] == 5000
    assert (await db.execute(text("SELECT count(DISTINCT student_id) FROM students"))).scalar() == 5000
