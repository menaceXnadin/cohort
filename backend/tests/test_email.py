"""Outgoing email: off by default, queued with the change, sent by the worker
(docs/system/architecture.md, "Email"). No test ever opens a connection to a mail server."""
import re
import smtplib
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.clock import utc_now
from app.core.config import settings
from app.models import EmailOutbox
from app.services import email_outbox

FORGOT = "/api/auth/forgot-password"


class FakeServer:
    """Stands in for ``smtplib.SMTP``; ``errors`` are raised in turn, one per mail."""

    def __init__(self):
        self.sent, self.errors, self.connections = [], [], 0

    def send_message(self, message):
        if self.errors and (error := self.errors.pop(0)):
            raise error
        self.sent.append(message)

    def quit(self):
        pass


@pytest.fixture
def mail(monkeypatch):
    """Email switched on, with a fake server."""
    monkeypatch.setattr(settings, "email_enabled", True)
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(settings, "smtp_from", "Campus <no-reply@campus.example>")
    server = FakeServer()

    def connect():
        server.connections += 1
        return server

    monkeypatch.setattr(email_outbox, "_connect", connect)
    return server


async def _queue(db):
    return list((await db.execute(
        select(EmailOutbox).order_by(EmailOutbox.id).execution_options(populate_existing=True))).scalars())


async def _make_due(db):
    await db.execute(update(EmailOutbox).values(next_attempt_at=utc_now()))


def _text(message):
    return message.get_body(("plain",)).get_content()


async def test_nothing_is_queued_or_sent_while_email_is_off(client, db, factory, auth_headers):
    student, admin = await factory.student(), await factory.admin()
    assert settings.email_enabled is False
    res = await client.post(FORGOT, json={"email": student.user.email})
    assert res.json()["delivery"] == "admin"
    res = await client.post("/api/notifications/", headers=auth_headers(admin),
                            json={"title": "Hi", "message": "There", "send_email": True})
    assert res.status_code == 400
    assert await _queue(db) == []
    with pytest.raises(RuntimeError):
        email_outbox._connect()


def test_a_host_alone_does_not_switch_email_on(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    assert not email_outbox.enabled()


async def test_forgotten_password_from_request_to_new_password(client, db, factory, mail):
    student = await factory.student(full_name="Mina <b>Rai</b>")
    known = await client.post(FORGOT, json={"email": student.user.email})
    unknown = await client.post(FORGOT, json={"email": "nobody@example.com"})
    assert known.json() == unknown.json() and known.json()["delivery"] == "email"

    assert await email_outbox.send_due(db) == 1
    [message] = mail.sent
    assert student.user.email in message["To"] and "no-reply@campus.example" in message["From"]
    token = re.search(r"http://frontend\.test/reset-password\?token=(\S+)", _text(message)).group(1)
    assert "<b>Rai" not in message.get_body(("html",)).get_content()
    [row] = await _queue(db)
    assert row.sent_at and token not in str(vars(row))

    res = await client.post("/api/auth/reset-password", json={"token": token, "new_password": "a-brand-new-password"})
    assert res.status_code == 200, res.text
    await email_outbox.send_due(db)
    assert mail.sent[-1]["Subject"] == "Your password was changed"
    assert await email_outbox.send_due(db) == 0  # nothing is sent twice


async def test_reset_mails_are_limited_and_keep_earlier_links(client, db, factory, mail):
    student = await factory.student()
    for _ in range(5):
        await client.post(FORGOT, json={"email": student.user.email})
    await email_outbox.send_due(db)
    assert len(mail.sent) == email_outbox.MAX_RESETS_PER_HOUR
    first = re.search(r"token=(\S+)", _text(mail.sent[0])).group(1)
    res = await client.post("/api/auth/reset-password", json={"token": first, "new_password": "a-brand-new-password"})
    assert res.status_code == 200


async def test_deactivated_accounts_get_nothing(client, db, factory, mail):
    student = await factory.student(is_active=False)
    await client.post(FORGOT, json={"email": student.user.email})
    assert await _queue(db) == []


async def test_stale_reset_request_is_dropped(client, db, factory, mail):
    student = await factory.student()
    await client.post(FORGOT, json={"email": student.user.email})
    await db.execute(update(EmailOutbox).values(created_at=utc_now() - timedelta(hours=2)))
    await email_outbox.send_due(db)
    [row] = await _queue(db)
    assert mail.sent == [] and row.failed_at and mail.connections == 0


async def test_temporary_failure_is_retried_and_does_not_block_others(client, db, factory, mail):
    first, second = await factory.student(), await factory.student()
    for student in (first, second):
        await email_outbox.enqueue(db, email_outbox.PASSWORD_CHANGED, student.user.id)
    mail.errors = [smtplib.SMTPServerDisconnected("gone")]
    await email_outbox.send_due(db)
    assert [m["To"] for m in mail.sent] and second.user.email in mail.sent[0]["To"]
    failed, sent = await _queue(db)
    assert failed.sent_at is None and failed.failed_at is None and failed.next_attempt_at > utc_now()
    assert "SMTPServerDisconnected" in failed.last_error and sent.sent_at

    assert await email_outbox.send_due(db) == 0  # not due yet
    await _make_due(db)
    await email_outbox.send_due(db)
    assert first.user.email in mail.sent[-1]["To"]


async def test_gives_up_after_the_last_retry_or_a_permanent_refusal(db, factory, mail):
    student = await factory.student()
    await email_outbox.enqueue(db, email_outbox.PASSWORD_CHANGED, student.user.id)
    mail.errors = [smtplib.SMTPRecipientsRefused({"x@y.z": (550, b"no such user")})]
    await email_outbox.send_due(db)
    [row] = await _queue(db)
    assert row.failed_at and row.attempts == 1

    await email_outbox.enqueue(db, email_outbox.PASSWORD_CHANGED, student.user.id)
    tries = len(email_outbox.RETRY_AFTER) + 1
    mail.errors = [OSError("down")] * tries
    for _ in range(tries):
        await _make_due(db)
        await email_outbox.send_due(db)
    row = (await _queue(db))[-1]
    assert row.failed_at and row.attempts == tries and mail.sent == []


async def test_notification_goes_to_the_people_it_is_addressed_to(client, db, factory, auth_headers, mail):
    admin = await factory.admin()
    faculty = await factory.faculty()
    target = await factory.student(faculty=faculty, semester=3)
    await factory.student(faculty=faculty, semester=4)
    await factory.student(faculty=faculty, semester=3, is_active=False)
    res = await client.post("/api/notifications/", headers=auth_headers(admin), json={
        "title": "Exam\nroom", "message": "Use <room> 4", "scope": "faculty_specific", "target_faculty_id": faculty.id,
        "target_semester": 3, "action_url": "https://evil.example/login", "send_email": True})
    assert res.status_code == 200 and res.json()["emails_queued"] == 1, res.text
    await email_outbox.send_due(db)
    [message] = mail.sent
    assert target.user.email in message["To"] and message["Subject"] == "Exam room"
    html = message.get_body(("html",)).get_content()
    assert "Use &lt;room&gt; 4" in html and "evil.example" not in html + _text(message)


async def test_withdrawn_notification_is_not_mailed(client, db, factory, auth_headers, mail):
    h, student = auth_headers(await factory.admin()), await factory.student()
    created = (await client.post("/api/notifications/", headers=h, json={
        "title": "Oops", "message": "Wrong", "scope": "individual", "target_user_id": student.user.id,
        "send_email": True})).json()
    assert (await client.delete(f"/api/notifications/{created['notification_id']}", headers=h)).status_code == 200
    await email_outbox.send_due(db)
    assert mail.sent == []


async def test_account_mails_overtake_a_big_announcement(client, db, factory, auth_headers, mail):
    h, student = auth_headers(await factory.admin()), await factory.student()
    for _ in range(email_outbox.BATCH_SIZE):
        await factory.student()
    res = await client.post("/api/notifications/", headers=h, json={"title": "All", "message": "Hi", "send_email": True})
    assert res.json()["emails_queued"] > email_outbox.BATCH_SIZE
    await client.post(FORGOT, json={"email": student.user.email})
    assert await email_outbox.send_due(db) == email_outbox.BATCH_SIZE
    assert mail.sent[0]["Subject"] == "Reset your password"
    assert mail.connections == 1

    status = (await client.get("/api/notifications/email-status", headers=h)).json()
    assert status["enabled"] and status["sent_last_24h"] == email_outbox.BATCH_SIZE and status["waiting"] > 0


async def test_purge_forgets_only_old_finished_mails(db, factory, mail):
    student = await factory.student()
    for _ in range(3):
        await email_outbox.enqueue(db, email_outbox.PASSWORD_CHANGED, student.user.id)
    old_sent, old_waiting, new_sent = await _queue(db)
    long_ago = utc_now() - timedelta(days=60)
    old_sent.created_at = old_sent.sent_at = old_waiting.created_at = long_ago
    new_sent.sent_at = utc_now()
    await db.flush()
    await email_outbox.purge(db)
    assert [r.id for r in await _queue(db)] == [old_waiting.id, new_sent.id]
