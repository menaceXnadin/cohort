"""What the evening email tells a guardian (DOMAIN_RULES §14): classes missed, results published,
new fees, and fees that are due soon or overdue. Only reads; ``email_outbox`` queues and sends.

News is found by when it was fixed (a class finalized, a sheet published, a charge added), so
consecutive periods never tell the same thing twice. Marks aren't in the email.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Sequence

from sqlalchemy import and_, or_, select

from app.core.clock import to_app_tz
from app.models import (
    AttendanceRecord, AttendanceStatus, ClassSession, FeeCharge, GuardianLink, ResultSheet, SessionStatus, Student,
    StudentResult, Subject, User,
)
from app.services import fees
from app.services.results import PUBLISHED

REMIND_BEFORE = timedelta(days=3)
MAX_LINES = 10  # of one sort for one student


def _missed(since: datetime, until: datetime) -> list:
    return [AttendanceRecord.session_id == ClassSession.id, AttendanceRecord.status == AttendanceStatus.absent,
            AttendanceRecord.excluded_from_metrics.is_(False), ClassSession.status == SessionStatus.held,
            ClassSession.finalized_at > since, ClassSession.finalized_at <= until]


def _published(since: datetime, until: datetime) -> list:
    return [StudentResult.sheet_id == ResultSheet.id, ResultSheet.status == PUBLISHED,
            ResultSheet.published_at > since, ResultSheet.published_at <= until]


def _days(since: datetime, until: datetime) -> tuple[date, date]:
    return to_app_tz(since).date(), to_app_tz(until).date()


def recipients(since: datetime, until: datetime) -> Any:
    """Guardians who may have news, as a select of user ids. Paid fees are only left out when the mail is written."""
    first, last = _days(since, until)
    student, link = Student.id, GuardianLink
    return (
        select(link.guardian_id).join(Student, student == link.student_id).join(User, User.id == Student.user_id)
        .where(User.is_active.is_(True), link.email_updates.is_(True), or_(
            student.in_(select(AttendanceRecord.student_id).where(*_missed(since, until))),
            student.in_(select(StudentResult.student_id).where(*_published(since, until))),
            student.in_(select(FeeCharge.student_id).where(
                FeeCharge.cancelled_at.is_(None), FeeCharge.amount > 0, or_(
                    and_(FeeCharge.created_at > since, FeeCharge.created_at <= until),
                    and_(FeeCharge.due_on > first + REMIND_BEFORE, FeeCharge.due_on <= last + REMIND_BEFORE),
                    and_(FeeCharge.due_on >= first, FeeCharge.due_on < last)))),
        )).distinct())


def _day(d: date) -> str:
    return f"{d:%A} {d.day} {d:%B}"


def _rupees(amount: Decimal) -> str:
    return f"Rs. {amount:,.2f}".removesuffix(".00")


def _short(lines: Sequence[str], what: str) -> list[str]:
    left = len(lines) - MAX_LINES
    return [*lines[:MAX_LINES], *([f"and {left} more {what}"] if left > 0 else [])]


async def _of_student(db, student_id: int, since: datetime, until: datetime) -> list[str]:
    missed = (await db.execute(
        select(Subject.name, ClassSession.session_date, ClassSession.start_time, ClassSession.end_time)
        .select_from(AttendanceRecord).join(ClassSession, ClassSession.id == AttendanceRecord.session_id)
        .join(Subject, Subject.id == ClassSession.subject_id)
        .where(AttendanceRecord.student_id == student_id, *_missed(since, until))
        .order_by(ClassSession.session_date, ClassSession.start_time))).all()
    published = (await db.execute(
        select(Subject.name).select_from(StudentResult).join(ResultSheet, ResultSheet.id == StudentResult.sheet_id)
        .join(Subject, Subject.id == ResultSheet.subject_id)
        .where(StudentResult.student_id == student_id, *_published(since, until)).order_by(Subject.name))).scalars().all()
    (first, last), money = _days(since, until), []
    for charge, still_open in await fees.unpaid(db, student_id):
        what = f"{charge.description}, {_rupees(still_open)}"
        if since < charge.created_at <= until:
            money.append(f"New fee: {what}, due on {_day(charge.due_on)}")
        elif first + REMIND_BEFORE < charge.due_on <= last + REMIND_BEFORE:
            money.append(f"Fee due on {_day(charge.due_on)}: {what}")
        elif first <= charge.due_on < last:
            money.append(f"Fee overdue since {_day(charge.due_on)}: {what}")
    return [
        *_short([f"Missed {subject} on {_day(day)}, {start:%H:%M} to {end:%H:%M}" for subject, day, start, end in missed], "missed classes"),
        *_short([f"Results are out: {subject}" for subject in published], "results"),
        *_short(money, "fees"),
    ]


async def news(db, guardian_id: int, since: datetime, until: datetime) -> list[tuple[str, list[str]]]:
    """``(student's name, lines)`` for each of the guardian's students with news."""
    students = (await db.execute(
        select(Student.id, User.full_name).join(GuardianLink, GuardianLink.student_id == Student.id)
        .join(User, User.id == Student.user_id)
        .where(GuardianLink.guardian_id == guardian_id, GuardianLink.email_updates.is_(True), User.is_active.is_(True))
        .order_by(User.full_name, Student.id))).all()
    found = [(name, await _of_student(db, student_id, since, until)) for student_id, name in students]
    return [(name, lines) for name, lines in found if lines]


__all__ = ["news", "recipients"]
