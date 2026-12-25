"""Guardians (DOMAIN_RULES §14): who the office lets in, what they see, and that everything else is closed."""
from __future__ import annotations

from datetime import date, datetime
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select, text

from app.models import AuditLog, User
from app.services import email_outbox
from tests.test_email import _text, mail  # noqa: F401
from tests.test_route_guards import PUBLIC_MUTATING_ROUTES, PUBLIC_READ_ROUTES, _dependency_calls

#: Everything a guardian may call. Adding to this list shows it to every guardian.
OPEN_TO_GUARDIANS = {
    ("GET", "/api/auth/me"), ("POST", "/api/auth/logout"), ("POST", "/api/auth/refresh-token"),
    ("POST", "/api/auth/change-password"),
    ("GET", "/api/guardian/students"),
    ("PUT", "/api/guardian/students/{student_id}/email-updates"),  # their own emails, not a record
    ("GET", "/api/guardian/students/{student_id}/attendance"),
    ("GET", "/api/guardian/students/{student_id}/attendance/records"),
    ("GET", "/api/guardian/students/{student_id}/results"),
    ("GET", "/api/guardian/students/{student_id}/fees"),
    ("GET", "/api/guardian/students/{student_id}/fees/payments/{payment_id}"),
}
#: Already open to people who haven't signed in, so to guardians too.
PUBLIC_READS = PUBLIC_READ_ROUTES | {
    ("GET", "/"), ("GET", "/api/faculties/"), ("GET", "/api/face-recognition/service-status"),
    ("GET", "/api/admin/academic-calendar/current"), ("GET", "/api/admin/academic-calendar/defaults"),
    ("GET", "/api/admissions/open"), ("GET", "/api/university"), ("GET", "/api/university/logo"),
}
SITA = {"full_name": "Sita Rai", "email": "sita@example.com", "relation": "mother"}
PASSWORD = "a-new-password-1"


def test_everything_else_is_closed_to_guardians(app):
    from app.api import dependencies

    reachable = set()
    for route in app.routes:
        if isinstance(route, APIRoute) and dependencies.get_current_user not in set(_dependency_calls(route.dependant)):
            reachable |= {(method, route.path) for method in route.methods}
    assert reachable - set(PUBLIC_MUTATING_ROUTES) - PUBLIC_READS == OPEN_TO_GUARDIANS


@pytest.fixture
async def school(client, db, factory, frozen_now, auth_headers):
    class S:
        pass

    s = S()
    s.clock = frozen_now(datetime(2025, 10, 1, 9, 0))
    s.faculty = await factory.faculty(name="Science")
    s.ana, s.bo, s.cy = [await factory.student(faculty=s.faculty, full_name=n, enrolled_on=date(2025, 1, 1)) for n in ("Ana", "Bo", "Cy")]
    s.term = await factory.term(start_date="2025-09-01", end_date="2026-01-16", semester_name="Autumn")
    s.office = auth_headers(await factory.admin(permissions=["manage_students", "manage_fees"]))
    s.a = auth_headers(s.ana)
    await db.commit()

    async def send(method, path, /, body=None, headers=None, **params):
        return await client.request(method, f"/api{path}", headers=headers or s.office, json=body, params=params)

    async def add(student, **over):
        return await send("POST", f"/guardians/students/{student.id}", {**SITA, **over})

    async def sign_in(url=None, email=SITA["email"]):
        """Choose the password with the set-up link, then sign in."""
        if url:
            res = await client.post("/api/auth/reset-password", json={"token": url.split("token=")[1], "new_password": PASSWORD})
            assert res.status_code == 200, res.text
        return await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})

    async def guardian(student):
        token = (await sign_in((await add(student)).json()["setup_url"])).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    s.send, s.add, s.sign_in, s.guardian = send, add, sign_in, guardian
    return s


def _code(res):
    return res.status_code, res.json()["detail"]["code"]


async def test_guardian_signs_in_and_sees_only_linked_students(school):
    s = school
    made = (await s.add(s.ana)).json()
    signed_in = (await s.sign_in(made["setup_url"])).json()
    assert signed_in["user"]["role"] == "guardian"
    me = {"Authorization": f"Bearer {signed_in['access_token']}"}
    assert [(x["name"], x["relation"]) for x in (await s.send("GET", "/guardian/students", headers=me)).json()] == [("Ana", "mother")]
    for part in ("attendance", "attendance/records", "results", "fees"):
        assert (await s.send("GET", f"/guardian/students/{s.ana.id}/{part}", headers=me)).status_code == 200, part
        assert (await s.send("GET", f"/guardian/students/{s.bo.id}/{part}", headers=me)).status_code == 404, part
    for path in ("/students/", f"/students/{s.ana.id}", "/fees/me", "/results/me", "/notifications/", f"/guardians/students/{s.ana.id}"):
        assert (await s.send("GET", path, headers=me)).status_code == 403, path
    # Students and staff have no guardian portal.
    assert (await s.send("GET", "/guardian/students", headers=s.a)).status_code == 403
    assert (await s.send("GET", f"/guardian/students/{s.ana.id}/fees")).status_code == 403
    # Ana can see who is looking.
    assert [g["full_name"] for g in (await s.send("GET", "/guardians/me", headers=s.a)).json()] == ["Sita Rai"]


async def test_attendance_matches_the_students_own_page(school, db, factory):
    s = school
    subject = await factory.subject(faculty=s.faculty, name="Physics")
    slot = await factory.class_schedule(subject=subject, faculty=s.faculty, day_of_week="MONDAY")
    for day, status, session in (("2025-09-15", "present", "held"), ("2025-09-22", "absent", "held"), ("2025-09-29", "absent", "cancelled")):
        session_id = (await db.execute(text(
            "INSERT INTO class_sessions (schedule_id, session_date, start_time, end_time, subject_id, faculty_id, semester, status) "
            "VALUES (:slot, :day, '09:00', '10:00', :subject, :faculty, 1, :status) RETURNING id"),
            {"slot": slot.id, "day": date.fromisoformat(day), "subject": subject.id, "faculty": s.faculty.id, "status": session})).scalar_one()
        await factory.attendance_record(student=s.ana, subject=subject, date=day, status=status, session_id=session_id)
    await db.commit()
    me = await s.guardian(s.ana)
    seen = (await s.send("GET", f"/guardian/students/{s.ana.id}/attendance", headers=me)).json()
    own = (await s.send("GET", "/student-attendance/summary", headers=s.a)).json()
    assert (seen["overall"]["percentage"], seen["overall"]["attended"], seen["overall"]["considered"]) == (50, 1, 2)
    assert seen["overall"] == own["overall"] and seen["per_subject"] == own["per_subject"]
    url = f"/guardian/students/{s.ana.id}/attendance/records"
    history = (await s.send("GET", url, headers=me)).json()
    assert (history["total"], [(r["date"], r["status"]) for r in history["records"]]) == (2, [("2025-09-22", "absent"), ("2025-09-15", "present")])
    assert set(history["records"][0]) == {"id", "date", "start_time", "end_time", "subject_name", "status"}
    assert (await s.send("GET", url, headers=me, status="absent")).json()["total"] == 1


async def test_fees_and_receipts(school):
    s = school
    me = await s.guardian(s.ana)
    receipts = []
    for student in (s.ana, s.bo):
        await s.send("POST", f"/fees/students/{student.id}/charges", {"kind": "charge", "description": "Lab", "amount": 500, "due_on": "2025-10-15"})
        receipts.append((await s.send("POST", f"/fees/students/{student.id}/payments", {
            "amount": 200, "method": "cash", "paid_on": "2025-10-01", "request_id": str(uuid4())})).json()["id"])
    account = (await s.send("GET", f"/guardian/students/{s.ana.id}/fees", headers=me)).json()
    assert account == (await s.send("GET", "/fees/me", headers=s.a)).json() and account["balance"] == 300
    url = f"/guardian/students/{s.ana.id}/fees/payments"
    assert (await s.send("GET", f"{url}/{receipts[0]}", headers=me)).json()["amount"] == 200
    assert (await s.send("GET", f"{url}/{receipts[1]}", headers=me)).status_code == 404


async def test_one_account_for_several_students(school):
    s = school
    me = await s.guardian(s.ana)
    # The office is shown whose address it is first, whatever the capitals.
    res = await s.add(s.bo, email="SITA@example.com", full_name="S. Rai")
    assert _code(res) == (409, "guardian_exists")
    assert res.json()["detail"]["details"] == {"full_name": "Sita Rai", "students": ["Ana"]}
    assert _code(await s.add(s.ana)) == (409, "already_linked")
    linked = await s.add(s.bo, use_existing=True, relation="other")
    assert linked.status_code == 200 and linked.json()["setup_url"] is None
    assert [x["name"] for x in (await s.send("GET", "/guardian/students", headers=me)).json()] == ["Ana", "Bo"]


async def test_removing_the_last_student_ends_the_account(school, db):
    s = school
    first = (await s.add(s.ana)).json()
    second = (await s.add(s.bo, use_existing=True)).json()
    me = {"Authorization": f"Bearer {(await s.sign_in(first['setup_url'])).json()['access_token']}"}
    assert (await s.send("DELETE", f"/guardians/{first['id']}")).status_code == 200
    assert (await s.send("GET", f"/guardian/students/{s.ana.id}/fees", headers=me)).status_code == 404
    assert (await s.send("GET", f"/guardian/students/{s.bo.id}/fees", headers=me)).status_code == 200
    assert (await s.send("DELETE", f"/guardians/{second['id']}")).status_code == 200
    assert (await s.send("GET", "/guardian/students", headers=me)).status_code == 401
    assert (await s.sign_in()).status_code == 401
    # Added again, the account needs a new password.
    again = (await s.add(s.ana, full_name="Sita Rai Thapa")).json()
    assert (await s.sign_in()).status_code == 401
    assert (await s.sign_in(again["setup_url"])).json()["user"]["full_name"] == "Sita Rai Thapa"
    log = (await db.execute(select(AuditLog.summary).where(AuditLog.entity_type == "guardian_link").order_by(AuditLog.id))).scalars().all()
    assert log[0] == f"Added guardian Sita Rai of Ana ({s.ana.student_id})" and log[2].startswith("Deleted guardian Sita Rai of Ana")


async def test_new_setup_link_replaces_the_first(school, client):
    s = school
    made = (await s.add(s.ana)).json()
    fresh = (await s.send("POST", f"/guardians/{made['id']}/setup-link")).json()["setup_url"]
    old = await client.post("/api/auth/reset-password", json={"token": made["setup_url"].split("token=")[1], "new_password": PASSWORD})
    assert old.status_code == 400
    assert (await s.sign_in(fresh)).status_code == 200


async def test_the_link_is_emailed_and_a_new_one_replaces_it(school, client, db, mail):  # noqa: F811
    s = school
    made = (await s.add(s.ana)).json()
    await s.send("POST", f"/guardians/{made['id']}/setup-link")
    await s.add(s.bo, use_existing=True)  # has an account, so no link
    await email_outbox.send_due(db)
    [message] = mail.sent
    assert message["To"] == "Sita Rai <sita@example.com>"
    assert "Ana" not in _text(message)  # the address may be mistyped
    assert (await s.sign_in(_text(message).split("Choose your password:\n")[1].split()[0])).status_code == 200


async def test_who_can_be_added_and_by_whom(school, db, factory, auth_headers):
    s = school
    assert _code(await s.add(s.ana, email=s.bo.user.email)) == (409, "email_in_use")
    assert (await s.add(s.ana, relation="neighbour")).status_code == 422
    reader = auth_headers(await factory.admin(permissions=["manage_fees"]))
    refused = await s.send("POST", f"/guardians/students/{s.ana.id}", SITA, headers=reader)
    assert _code(refused) == (403, "permission_required")
    assert (await s.send("GET", f"/guardians/students/{s.ana.id}", headers=reader)).json() == []
    # A removed student has no new guardians, and the ones they had stop seeing them.
    me = await s.guardian(s.cy)
    (await db.execute(select(User).where(User.id == s.cy.user_id))).scalar_one().is_active = False
    await db.commit()
    assert (await s.send("GET", "/guardian/students", headers=me)).json() == []
    assert (await s.send("GET", f"/guardian/students/{s.cy.id}/fees", headers=me)).status_code == 404
    assert _code(await s.add(s.cy, email="other@example.com")) == (409, "student_removed")


async def test_office_can_answer_a_guardians_forgotten_password(school):
    s = school
    await s.add(s.ana)
    res = await s.send("POST", "/auth/admin/generate-reset-link", {"email": SITA["email"]})
    assert res.json()["success"] is True
