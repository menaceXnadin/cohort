"""Emails to applicants (DOMAIN_RULES §15) and the evening summary for guardians (§14)."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import text

from app.services import email_outbox
from tests.test_admissions import uni  # noqa: F401
from tests.test_email import _make_due, _queue, _text, mail  # noqa: F401
from tests.test_guardians import SITA, school  # noqa: F401

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------- applicants


async def test_applicant_gets_the_reference_and_the_last_decision(uni, db, mail):  # noqa: F811
    u = uni
    res = (await u.apply()).json()
    assert res["emailed"] is True
    await email_outbox.send_due(db)
    [received] = mail.sent
    assert received["To"] == "Maya Rai <maya@example.com>" and res["reference"] in _text(received)
    assert "http://frontend.test/apply/status" in _text(received)

    [listed] = (await u.send("GET", f"/applications?round_id={u.round}")).json()["applications"]
    a = listed["id"]
    assert (await u.send("GET", f"/applications/{a}")).json()["emails_applicant"] is True
    await u.decide(a, "rejected", note="Wrong button")
    assert await email_outbox.send_due(db) == 0  # there is time to correct it
    await u.decide(a, "accepted", note="Bring the originals")
    await u.decide(a, "accepted", note="Bring the originals")  # nothing new
    assert [m.kind for m in await _queue(db) if m.sent_at is None] == ["application_decided"]
    await _make_due(db)
    await email_outbox.send_due(db)
    [_, decided] = mail.sent
    assert decided["Subject"] == "You have been accepted"
    assert "Bring the originals" in _text(decided) and "1 September 2027" in _text(decided) and "Wrong button" not in _text(decided)

    await u.decide(a, "waitlisted")
    await u.send("POST", "/withdraw", {"reference": res["reference"], "email": "maya@example.com"})
    await _make_due(db)
    await email_outbox.send_due(db)
    assert len(mail.sent) == 2  # who withdrew isn't told anything any more


async def test_applicants_get_nothing_while_email_is_off(uni, db):  # noqa: F811
    u = uni
    assert (await u.apply()).json()["emailed"] is False
    assert await _queue(db) == []


# ---------------------------------------------------------------------------- guardians


@pytest.fixture
async def news(school, db, factory, mail):  # noqa: F811
    """Sita is Ana's mother; one class is missed, one attended, and Bo (without a guardian) misses both."""
    s = school
    s.me = await s.guardian(s.ana)
    s.subject = await factory.subject(faculty=s.faculty, name="Physics")
    await email_outbox.send_due(db)  # that she chose a password
    s.slot = await factory.class_schedule(subject=s.subject, faculty=s.faculty, day_of_week="WEDNESDAY")

    async def held(day, status, finalized_at, student=s.ana):
        session_id = (await db.execute(text(
            "INSERT INTO class_sessions (schedule_id, session_date, start_time, end_time, subject_id, faculty_id, semester, status, finalized_at) "
            "VALUES (:slot, :day, '09:00', '10:00', :subject, :faculty, 1, 'held', :at) RETURNING id"),
            {"slot": s.slot.id, "day": date.fromisoformat(day), "subject": s.subject.id, "faculty": s.faculty.id,
             "at": datetime.fromisoformat(f"{finalized_at}+05:45")})).scalar_one()
        await factory.attendance_record(student=student, subject=s.subject, date=day, status=status, session_id=session_id)
        await db.commit()

    async def fee(description, due_on, added, amount=5000):
        await s.send("POST", f"/fees/students/{s.ana.id}/charges", {
            "kind": "charge", "description": description, "amount": amount, "due_on": due_on})
        await db.execute(text("UPDATE fee_charges SET created_at = :at WHERE description = :d"),
                         {"at": datetime.fromisoformat(f"{added}+05:45"), "d": description})
        await db.commit()

    async def evening(day, hour=18):
        """The texts sent on this evening."""
        s.clock.set(datetime(2025, 10, day, hour, 5))
        mail.sent.clear()
        await email_outbox.queue_guardian_summaries(db)
        await email_outbox.send_due(db)
        return [_text(m) for m in mail.sent]

    s.held, s.fee, s.evening = held, fee, evening
    return s


async def test_one_summary_in_the_evening_with_everything_new(news, db, mail):  # noqa: F811
    s = news
    await s.held("2025-10-01", "absent", "2025-10-01T10:20")
    await s.held("2025-09-24", "present", "2025-10-01T10:20")
    await s.fee("Lab fee", "2025-12-01", "2025-10-01T11:00")
    await s.fee("Exam fee", "2025-10-04", "2025-09-10T11:00", amount=1500.5)
    await s.fee("Library fee", "2025-09-30", "2025-09-10T11:00")
    await s.fee("Old fee", "2025-09-20", "2025-09-10T11:00")
    sheet = (await db.execute(text(
        "INSERT INTO result_sheets (term_id, faculty_id, semester, subject_id, status, rules, credits, published_at) "
        "VALUES (:t, :f, 1, :s, 'published', '{}', 3, '2025-10-01T12:00+05:45') RETURNING id"),
        {"t": s.term.id, "f": s.faculty.id, "s": s.subject.id})).scalar_one()
    await db.execute(text("INSERT INTO student_results (sheet_id, student_id, letter) VALUES (:s, :a, 'F')"), {"s": sheet, "a": s.ana.id})
    await db.commit()

    assert await s.evening(1, hour=17) == []
    [message] = await s.evening(1)
    assert mail.sent[0]["Subject"] == "News about Ana" and mail.sent[0]["To"] == f"Sita Rai <{SITA['email']}>"
    assert message.split("\n\n")[1].splitlines() == [
        "Ana",
        "- Missed Physics on Wednesday 1 October, 09:00 to 10:00",
        "- Results are out: Physics",
        "- Fee overdue since Tuesday 30 September: Library fee, Rs. 5,000",
        "- Fee due on Saturday 4 October: Exam fee, Rs. 1,500.50",
        "- New fee: Lab fee, Rs. 5,000, due on Monday 1 December",
    ]
    assert await s.evening(1, hour=20) == []  # once a day
    assert await s.evening(2) == []  # and nothing twice
    await s.held("2025-10-02", "absent", "2025-10-02T19:00")  # an evening class, after the mail went out
    [message] = await s.evening(3)
    assert "Thursday 2 October" in message and "Fee" not in message


async def test_paid_fees_and_corrected_absences_are_left_out(news, db):
    s = news
    await s.fee("Exam fee", "2025-10-04", "2025-09-10T11:00", amount=100)
    await s.send("POST", f"/fees/students/{s.ana.id}/payments", {
        "amount": 100, "method": "cash", "paid_on": "2025-10-01", "request_id": "5b0f3c0e-8a51-4a0e-9d0e-0d7f2f1f6a11"})
    await s.held("2025-10-01", "excused", "2025-10-01T10:20")
    await s.held("2025-09-24", "absent", "2025-10-01T10:20", student=s.bo)  # has no guardian
    assert await s.evening(1) == []


async def test_a_guardian_can_switch_the_summary_off(news, school, client):  # noqa: F811
    s = news
    url = f"/guardian/students/{s.ana.id}/email-updates"
    [listed] = (await s.send("GET", "/guardian/students", headers=s.me)).json()
    assert listed["email_updates"] is True
    assert (await s.send("PUT", url, {"on": False}, headers=s.me)).json() == {"email_updates": False}
    assert (await s.send("PUT", f"/guardian/students/{s.bo.id}/email-updates", {"on": False}, headers=s.me)).status_code == 404
    assert (await s.send("PUT", url, {"on": False}, headers=s.a)).status_code == 403
    await s.held("2025-10-01", "absent", "2025-10-01T10:20")
    assert await s.evening(1) == []


async def test_no_summaries_while_email_is_off(school, db):  # noqa: F811
    s = school
    await s.guardian(s.ana)
    [listed] = (await s.send("GET", "/guardian/students", headers=await _again(s))).json()
    assert listed["email_updates"] is None
    s.clock.set(datetime(2025, 10, 1, 19, 0))
    assert await email_outbox.queue_guardian_summaries(db) == 0
    assert (await db.execute(text("SELECT count(*) FROM job_runs WHERE job_name = 'guardian_summaries'"))).scalar_one() == 0


async def _again(s):
    return {"Authorization": f"Bearer {(await s.sign_in()).json()['access_token']}"}
