"""Email: requests queue a row, one background worker sends it (docs/system/architecture.md, "Email").

Nothing is queued or sent unless ``EMAIL_ENABLED`` is on and ``SMTP_HOST`` is set. Queueing happens in
the caller's transaction, so a rolled-back change sends nothing and a slow mail server never holds up
a request. Delivery is at-least-once: if the process dies between sending a mail and recording it,
that mail goes out again.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from html import escape
from typing import Any, NamedTuple, Optional, Sequence

from sqlalchemy import delete, func, insert, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import app_now, utc_now
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.sql_utils import in_ids
from app.models import AdmissionRound, Application, EmailOutbox, Faculty, JobRun, PasswordResetToken, User, UserRole
from app.models.notifications import EnhancedNotification
from app.services import auth_sessions, guardian_news, university

logger = logging.getLogger(__name__)

PASSWORD_RESET, PASSWORD_CHANGED, NOTIFICATION = "password_reset", "password_changed", "notification"
APPLICATION_RECEIVED, APPLICATION_DECIDED = "application_received", "application_decided"
GUARDIAN_SUMMARY = "guardian_summary"
ACCOUNT_SETUP = "account_setup"
BULK = (NOTIFICATION, GUARDIAN_SUMMARY, ACCOUNT_SETUP)  # may go to thousands; everything else goes first

BATCH_SIZE = 20
POLL_SECONDS = 10
SMTP_TIMEOUT_SECONDS = 20
#: Wait before each retry; after the last one the mail is given up.
RETRY_AFTER = [timedelta(minutes=m) for m in (1, 5, 30, 120, 480)]
#: A worker that took a mail and died releases it after this long.
CLAIM_TIME = timedelta(minutes=15)
#: Security mails that are this late would only confuse people.
MAX_AGE = {PASSWORD_RESET: timedelta(hours=1), PASSWORD_CHANGED: timedelta(days=2), GUARDIAN_SUMMARY: timedelta(days=2)}
MAX_RESETS_PER_HOUR = 3
KEEP_FINISHED = timedelta(days=30)
#: Time for the office to correct a wrong click before the applicant reads it.
DECISION_DELAY = timedelta(minutes=10)
SUMMARY_JOB = "guardian_summaries"  # in job_runs: when summaries were last queued
SUMMARY_LOCK = 720_114  # pg advisory lock
#: How far a summary looks back after a pause, such as a server that was off.
SUMMARY_REACH = timedelta(days=7)


class Job(NamedTuple):
    """A taken queue row. Not the ORM object: that one expires when a failed mail rolls back."""
    id: int
    kind: str
    user_id: Optional[int]
    notification_id: Optional[int]
    application_id: Optional[int]
    since: Optional[datetime]
    until: Optional[datetime]
    created_at: datetime
    attempts: int


def enabled() -> bool:
    return bool(settings.email_enabled and settings.smtp_host)


# ------------------------------------------------------------------------------ queueing
async def enqueue(db: AsyncSession, kind: str, user_id: int) -> None:
    """Queue a mail about the user's own account. Does nothing while email is off. The caller commits."""
    if enabled():
        now = utc_now()
        await db.execute(insert(EmailOutbox).values(kind=kind, user_id=user_id, created_at=now, next_attempt_at=now))


async def enqueue_password_reset(db: AsyncSession, user_id: int) -> None:
    """Queue a reset link, at most ``MAX_RESETS_PER_HOUR``: anyone can ask for someone else's."""
    recent = (await db.execute(select(func.count()).select_from(EmailOutbox).where(
        EmailOutbox.user_id == user_id, EmailOutbox.kind == PASSWORD_RESET,
        EmailOutbox.created_at > utc_now() - timedelta(hours=1),
    ))).scalar_one()
    if recent < MAX_RESETS_PER_HOUR:
        await enqueue(db, PASSWORD_RESET, user_id)


async def enqueue_notification(db: AsyncSession, notification_id: int, recipients: Any) -> int:
    """Queue one mail per active user in ``recipients`` (a select of user ids; may be the whole
    university, so the ids never leave the database). Returns how many."""
    if not enabled():
        return 0
    now = utc_now()
    rows = select(literal(NOTIFICATION), User.id, literal(notification_id), literal(now), literal(now)).where(
        User.id.in_(recipients), User.is_active.is_(True))
    result = await db.execute(insert(EmailOutbox).from_select(
        ["kind", "user_id", "notification_id", "created_at", "next_attempt_at"], rows))
    return result.rowcount


async def enqueue_setup_links(db: AsyncSession, user_ids: Sequence[int]) -> None:
    """Queue a mail with a link to choose the first password; it replaces one that waits. The caller
    commits, and has stored a set-up link for each account: without an open one nothing is sent."""
    if not enabled() or not user_ids:
        return
    now, E = utc_now(), EmailOutbox
    await db.execute(delete(E).where(in_ids(E.user_id, user_ids), E.kind == ACCOUNT_SETUP,
                                     E.sent_at.is_(None), E.failed_at.is_(None)))
    await db.execute(insert(E), [{"kind": ACCOUNT_SETUP, "user_id": i, "created_at": now, "next_attempt_at": now} for i in user_ids])


async def enqueue_application(db: AsyncSession, kind: str, application_id: int) -> None:
    """Queue a mail to an applicant. A newer decision replaces one that wasn't sent yet. The caller commits."""
    if not enabled():
        return
    now, E = utc_now(), EmailOutbox
    if kind == APPLICATION_DECIDED:
        await db.execute(delete(E).where(E.application_id == application_id, E.kind == kind,
                                         E.sent_at.is_(None), E.failed_at.is_(None)))
    await db.execute(insert(E).values(kind=kind, application_id=application_id, created_at=now,
                                      next_attempt_at=now + (DECISION_DELAY if kind == APPLICATION_DECIDED else timedelta())))


async def queue_guardian_summaries(db: AsyncSession) -> int:
    """Once a day, after ``GUARDIAN_EMAIL_HOUR``: one mail for each guardian with news since the last
    time (called by the scheduler). Commits. Returns how many were queued."""
    now = app_now()
    slot = now.replace(hour=settings.guardian_email_hour, minute=0, second=0, microsecond=0)
    if not enabled() or now < slot:
        return 0
    if not (await db.execute(select(func.pg_try_advisory_xact_lock(SUMMARY_LOCK)))).scalar_one():
        return 0
    last = (await db.execute(select(func.max(JobRun.started_at)).where(JobRun.job_name == SUMMARY_JOB))).scalar()
    if last and last >= slot:
        await db.commit()
        return 0
    since = max(last or now - timedelta(days=1), now - SUMMARY_REACH)
    rows = select(literal(GUARDIAN_SUMMARY), User.id, literal(since), literal(now), literal(now), literal(now)).where(
        User.id.in_(guardian_news.recipients(since, now)), User.is_active.is_(True))
    queued = (await db.execute(insert(EmailOutbox).from_select(
        ["kind", "user_id", "since", "until", "created_at", "next_attempt_at"], rows))).rowcount
    db.add(JobRun(job_name=SUMMARY_JOB, started_at=now, finished_at=utc_now(), status="success", result={"queued": queued}))
    await db.commit()
    return queued


# ------------------------------------------------------------------------------- content
def _link(action_url: Optional[str]) -> str:
    """An address inside the app. Anything else falls back to the start page, so a notification
    can't be used to mail people a link to another site."""
    path = action_url or ""
    inside = path.startswith("/") and not path.startswith("//") and "\\" not in path
    return settings.frontend_base_url.rstrip("/") + (path if inside else "/")


def compose(to: User | Application, subject: str, paragraphs: list[str], link: Optional[tuple[str, str]] = None) -> EmailMessage:
    """A plain and an HTML version of the same text. ``link`` is (label, url)."""
    message = EmailMessage()
    sender_name, sender = parseaddr(settings.smtp_from or settings.smtp_user)
    message["From"] = formataddr((sender_name or settings.project_name, sender))
    message["To"] = formataddr((" ".join(to.full_name.split()), to.email))
    message["Subject"] = " ".join(subject.split())  # a line break here would start another header
    message["Date"] = formatdate()
    message["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2] or None)
    message["Auto-Submitted"] = "auto-generated"
    lines = [f"Hello {to.full_name},", *paragraphs]
    footer = f"Sent automatically by {settings.project_name}."
    message.set_content("\n\n".join([*lines, *([f"{link[0]}:\n{link[1]}"] if link else []), footer]) + "\n")
    body = "".join(f'<p style="margin:0 0 16px;white-space:pre-line">{escape(line)}</p>' for line in lines)
    if link:
        body += f'<p style="margin:0 0 16px"><a href="{escape(link[1])}">{escape(link[0])}</a></p>'
    message.add_alternative(
        '<!doctype html><html><body style="font-family:Segoe UI,Arial,sans-serif;font-size:15px;line-height:1.5">'
        f'{body}<p style="font-size:12px;color:#616161">{escape(footer)}</p></body></html>', subtype="html")
    return message


async def _to_applicant(db: AsyncSession, job: Job) -> Optional[EmailMessage]:
    """Says what the application is now, not what it was when the mail was queued."""
    row = await db.get(Application, job.application_id, populate_existing=True)
    if row is None or row.status == "withdrawn":
        return None
    round_, faculty = await db.get(AdmissionRound, row.round_id), await db.get(Faculty, row.faculty_id)
    place = f"{faculty.name}, {round_.name}" + (f", at {name}" if (name := (await university.get(db))["name"]) else "")
    see = ("See your application", _link("/apply/status"))
    reference = f"Your reference: {row.reference}"
    if job.kind == APPLICATION_RECEIVED:
        return compose(row, "We received your application", [
            f"We received your application for {place}.",
            f"{reference}\nKeep it. With it and this email address you can see your application on our website.",
            "We will email you when the office has decided.",
            "If you didn't apply, somebody used your address by mistake. You can ignore this email.",
        ], see)
    starts = f"{round_.starts_on.day} {round_.starts_on:%B %Y}"
    said = {
        "accepted": ("You have been accepted", f"You have a place: {place}. Classes start on {starts}. "
                                               "The office will give you your student account."),
        "waitlisted": ("You are on the waiting list", f"All seats are taken for now: {place}. "
                                                      "You get one if somebody gives theirs up."),
        "rejected": ("About your application", f"We are sorry, we could not offer you a place: {place}."),
    }.get("accepted" if row.status == "enrolled" else row.status)
    if said is None:
        return None
    note = [f"From the office:\n{row.decision_note}"] if row.decision_note else []
    return compose(row, said[0], [said[1], *note, reference], see)


async def _setup(db: AsyncSession, user: User) -> Optional[EmailMessage]:
    """A link of its own, next to the one the office has; choosing a password ends both."""
    T = PasswordResetToken
    if (await db.execute(select(T.id).where(T.user_id == user.id, T.purpose == "setup", T.is_used.is_(False),
                                            T.expires_at > utc_now()).limit(1))).first() is None:
        return None  # the person already chose a password with the office's link
    row, raw = auth_sessions.new_reset_token(user.id, "setup")
    db.add(row)
    await db.commit()  # the link must work before it is in someone's inbox
    school = (await university.get(db))["name"]
    what = {UserRole.guardian: "With it you see the attendance, results and fees of your student.",
            UserRole.faculty: "With it you see your timetable and take the registers of your classes.",
            UserRole.admin: "With it you do the work of the office.",
            }.get(user.role, "With it you see your classes, attendance, results and fees.")
    return compose(user, "Your new account", [
        f"{school or 'The university'} made an account for you in {settings.project_name}. {what}",
        f"Choose your password with the link below. It works once, for {auth_sessions.SETUP_LINK_LIFETIME.days} days. "
        f"Then sign in with {user.email}.",
        "Don't pass this email on: whoever has the link can open your account. If you don't know why you got it, "
        "don't use the link and tell the university.",
    ], ("Choose your password", auth_sessions.reset_url(raw)))


async def _build(db: AsyncSession, job: Job) -> Optional[EmailMessage]:
    """The mail for a queued row, or ``None`` when it is no longer wanted."""
    if job.application_id is not None:
        return await _to_applicant(db, job)
    user = await db.get(User, job.user_id)
    max_age = MAX_AGE.get(job.kind)
    if user is None or not user.is_active or (max_age and utc_now() - job.created_at > max_age):
        return None
    if job.kind == PASSWORD_RESET:
        row, raw = auth_sessions.new_reset_token(user.id)
        db.add(row)
        await db.commit()  # the link must work before it is in someone's inbox
        return compose(user, "Reset your password", [
            "Someone asked to reset the password of your account. If it was you, use the link below. "
            "It works once, for one hour.",
            "If it wasn't you, ignore this email. Your password stays the same.",
        ], ("Choose a new password", f"{settings.frontend_base_url.rstrip('/')}/reset-password?token={raw}"))
    if job.kind == ACCOUNT_SETUP:
        return await _setup(db, user)
    if job.kind == PASSWORD_CHANGED:
        return compose(user, "Your password was changed", [
            "The password of your account was just changed, and other devices were signed out.",
            "If it wasn't you, reset your password now and tell an administrator.",
        ], ("Reset password", _link("/forgot-password")))
    if job.kind == GUARDIAN_SUMMARY:
        news = await guardian_news.news(db, user.id, job.since, job.until)
        if not news:
            return None
        return compose(user, f"News about {news[0][0] if len(news) == 1 else f'{len(news)} students'}", [
            *("\n".join([name, *(f"- {line}" for line in lines)]) for name, lines in news),
            "You get this email only on days with news. You can turn it off under My account.",
        ], ("Open in " + settings.project_name, _link("/guardian")))
    notification = await db.get(EnhancedNotification, job.notification_id)
    if notification is None or not notification.is_active or (
            notification.expires_at and notification.expires_at <= utc_now()):
        return None
    return compose(user, notification.title, [notification.message, f"From {notification.sender_name}"],
                   ("Open in " + settings.project_name, _link(notification.action_url)))


# ------------------------------------------------------------------------------- sending
def _connect() -> smtplib.SMTP:
    if not enabled():  # belt and braces: no code path may reach a mail server while email is off
        raise RuntimeError("Email is off")
    if settings.smtp_security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS,
                                                context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS)
    try:
        if settings.smtp_security == "starttls":
            server.starttls(context=ssl.create_default_context())
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password)
    except Exception:
        server.close()
        raise
    return server


def _disconnect(server: smtplib.SMTP) -> None:
    try:
        server.quit()
    except (smtplib.SMTPException, OSError):
        server.close()


def _is_permanent(exc: Exception) -> bool:
    """The server refused this mail or address for good (5xx), so trying again is pointless."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return all(500 <= code < 600 for code, _ in exc.recipients.values())
    return isinstance(exc, smtplib.SMTPDataError) and 500 <= exc.smtp_code < 600


async def _claim(db: AsyncSession) -> list[Job]:
    """Take the next due mails. Several workers never take the same one. Mails to one person go first:
    nobody should wait for a reset link behind an announcement to everyone."""
    now = utc_now()
    E = EmailOutbox
    # MATERIALIZED: as a plain subquery the planner may run it twice and take more than one batch.
    due = select(E.id).where(
        E.sent_at.is_(None), E.failed_at.is_(None), E.next_attempt_at <= now,
    ).order_by(E.kind.in_(BULK), E.next_attempt_at, E.id).limit(BATCH_SIZE).with_for_update(
        skip_locked=True).cte("due").prefix_with("MATERIALIZED", dialect="postgresql")
    rows = (await db.execute(
        update(E).where(E.id == due.c.id).values(attempts=E.attempts + 1, next_attempt_at=now + CLAIM_TIME)
        .returning(E.id, E.kind, E.user_id, E.notification_id, E.application_id, E.since, E.until,
                   E.created_at, E.attempts)
        .execution_options(synchronize_session=False)
    )).all()
    await db.commit()
    return sorted((Job(*row) for row in rows), key=lambda j: (j.kind in BULK, j.id))


async def _finish(db: AsyncSession, job_id: int, **values: Any) -> None:
    await db.execute(update(EmailOutbox).where(EmailOutbox.id == job_id).values(**values))
    await db.commit()


async def send_due(db: AsyncSession) -> int:
    """Send one batch over one connection. Returns how many mails were taken."""
    jobs = await _claim(db)
    server: Optional[smtplib.SMTP] = None
    try:
        for job in jobs:
            try:
                message = await _build(db, job)
                if message is None:
                    await _finish(db, job.id, failed_at=utc_now(), last_error="No longer needed")
                    continue
                if server is None:
                    server = await asyncio.to_thread(_connect)
                await asyncio.to_thread(server.send_message, message)
            except Exception as exc:
                await db.rollback()
                if server is not None:  # its state is unknown now; the next mail gets a new connection
                    await asyncio.to_thread(_disconnect, server)
                    server = None
                values: dict[str, Any] = {"last_error": f"{type(exc).__name__}: {exc}"[:500]}
                if _is_permanent(exc) or job.attempts > len(RETRY_AFTER):
                    values["failed_at"] = utc_now()
                else:
                    values["next_attempt_at"] = utc_now() + RETRY_AFTER[job.attempts - 1]
                await _finish(db, job.id, **values)
                logger.warning("Email %s not sent (attempt %s): %s", job.id, job.attempts, type(exc).__name__)
            else:
                await _finish(db, job.id, sent_at=utc_now(), last_error=None)
    finally:
        if server is not None:
            await asyncio.to_thread(_disconnect, server)
    return len(jobs)


async def purge(db: AsyncSession) -> None:
    """Forget mails that were sent or given up a month ago."""
    await db.execute(delete(EmailOutbox).where(
        EmailOutbox.created_at < utc_now() - KEEP_FINISHED,
        EmailOutbox.sent_at.is_not(None) | EmailOutbox.failed_at.is_not(None)))
    await db.commit()


async def status(db: AsyncSession) -> dict[str, Any]:
    """Queue length and the last 24 hours, for the notifications page."""
    if not enabled():
        return {"enabled": False, "waiting": 0, "sent_last_24h": 0, "failed_last_24h": 0}
    since: datetime = utc_now() - timedelta(hours=24)
    E = EmailOutbox
    waiting = (await db.execute(select(func.count()).where(E.sent_at.is_(None), E.failed_at.is_(None)))).scalar_one()
    sent, failed = (await db.execute(
        select(func.count(E.sent_at), func.count(E.failed_at)).where(E.created_at > since))).one()
    return {"enabled": True, "waiting": waiting, "sent_last_24h": sent, "failed_last_24h": failed}


class EmailWorker:
    """One asyncio task that empties the queue."""

    def __init__(self) -> None:
        self.task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if not enabled():
            logger.info("Email is off (EMAIL_ENABLED=%s, SMTP_HOST %s)", settings.email_enabled,
                        "set" if settings.smtp_host else "empty")
        elif settings.run_scheduler and self.task is None:
            self.task = asyncio.create_task(self._run(), name="cohort-email")
            logger.info("Email worker started")

    async def stop(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            taken = 0
            try:
                async with AsyncSessionLocal() as db:
                    taken = await send_due(db)
            except Exception:
                logger.exception("Error in the email worker")  # keep running
            if taken < BATCH_SIZE:
                await asyncio.sleep(POLL_SECONDS)


email_worker = EmailWorker()
