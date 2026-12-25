"""Leave (DOMAIN_RULES §5b): requests of students, teachers and other staff, and the decisions on them.

The only writer of ``leave_requests``. What approved student leave does to attendance is up to
``attendance_recording.apply_leave``. Functions flush at most; the caller commits.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, NamedTuple, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from app.core.clock import app_now, app_today
from app.core.permissions import MANAGE_LEAVE
from app.core.sql_utils import in_ids
from app.models import (
    Admin, AttendanceRecord, AttendanceStatus, ClassSession, EnhancedNotification, Faculty, LeaveRequest,
    NotificationPriority, NotificationScope, NotificationType, Staff, Student, Subject, Teacher, User,
)
from app.services import leave_balance
from app.services.attendance_policy import get_attendance_policy
from app.services.attendance_recording import apply_leave
from app.services.domain_errors import DomainError, not_found
from app.services.instructional_calendar import compute_expected_sessions, daterange, load_events, load_schedules
from app.services.term_service import load_terms

PENDING, APPROVED, REJECTED, CANCELLED = "pending", "approved", "rejected", "cancelled"
MAX_DAYS = 90
#: People report sick leave after the fact; older absences are corrected by an admin in Attendance.
MAX_DAYS_BACK = 14
MAX_DAYS_AHEAD = 180
MAX_RECORDED = 366  # days, for leave the staff office records itself; also how far back or ahead
CLASSES_SHOWN = 100


class Person(NamedTuple):
    """Who asks for leave: exactly one of the ids is set."""
    user: Optional[User]  # staff can be without an account
    student_id: Optional[int]
    teacher_id: Optional[int]
    staff_id: Optional[int] = None

    @property
    def mine(self):
        if self.staff_id:
            return LeaveRequest.staff_id == self.staff_id
        return LeaveRequest.student_id == self.student_id if self.student_id else LeaveRequest.teacher_id == self.teacher_id


def _error(code: str, message: str, http_status: int = 409, **details: Any) -> DomainError:
    return DomainError(code, message, http_status=http_status, details=details)


def _day(day: date) -> str:
    return f"{day:%B} {day.day}"


def _days(leave: LeaveRequest) -> str:
    return _day(leave.start_date) if leave.start_date == leave.end_date else f"{_day(leave.start_date)} to {_day(leave.end_date)}"


async def _locked(db, leave_id: int, *where) -> LeaveRequest:
    # NO KEY UPDATE: a register linking a record to this leave must not wait for us while we wait for its class
    leave = (await db.execute(select(LeaveRequest).where(LeaveRequest.id == leave_id, *where)
                              .with_for_update(key_share=True).execution_options(populate_existing=True))).scalars().first()
    if leave is None:
        raise not_found("leave_request")
    return leave


async def request(db, person: Person, *, leave_type: str, start: date, end: date, reason: str) -> LeaveRequest:
    today = app_today()
    if end < start:
        raise _error("invalid_dates", "The last day can't be before the first day.", 422)
    if (end - start).days + 1 > MAX_DAYS:
        raise _error("too_long", f"One request can cover at most {MAX_DAYS} days.", 422)
    if start < today - timedelta(days=MAX_DAYS_BACK):
        raise _error("too_late", f"Leave can start at most {MAX_DAYS_BACK} days ago. Ask the administration about older absences.", 422)
    if start > today + timedelta(days=MAX_DAYS_AHEAD):
        raise _error("too_early", f"Leave can start at most {MAX_DAYS_AHEAD} days from now.", 422)
    leave = await _add(db, person, leave_type, start, end, reason)
    admins = await db.execute(select(User.id).join(Admin, Admin.user_id == User.id)
                              .where(User.is_active.isnot(False), Admin.permissions.any(MANAGE_LEAVE)))
    await _tell(db, admins.scalars().all(), person.user, "Leave request",
                f"{person.user.full_name} ({'student' if person.student_id else 'teacher'}) asks for leave: {_days(leave)}.", "/app/leave")
    return leave


async def record(db, person: Person, *, leave_type: str, start: date, end: date, reason: str, actor: User) -> LeaveRequest:
    """Leave of a member of staff that the office agreed on without a request."""
    today = app_today()
    if end < start:
        raise _error("invalid_dates", "The last day can't be before the first day.", 422)
    if (end - start).days + 1 > MAX_RECORDED or abs((start - today).days) > MAX_RECORDED:
        raise _error("too_long", "Leave can be a year long at most, and start at most a year from today. Check the year.", 422)
    leave = await _add(db, person, leave_type, start, end, reason)
    leave.status, leave.decided_by, leave.decided_at = APPROVED, actor.id, app_now()
    await db.flush()
    await _tell_requester(db, leave, actor, "Leave recorded", f"Your leave for {_days(leave)} was recorded.")
    return leave


async def _add(db, person: Person, leave_type: str, start: date, end: date, reason: str) -> LeaveRequest:
    # One request of a person at a time, so two can't overlap
    await db.execute(select(User.id).where(User.id == person.user.id).with_for_update(key_share=True) if person.user
                     else select(Staff.id).where(Staff.id == person.staff_id).with_for_update(key_share=True))
    other = (await db.execute(select(LeaveRequest).where(
        person.mine, LeaveRequest.status.in_([PENDING, APPROVED]), LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
    ).order_by(LeaveRequest.start_date).limit(1))).scalars().first()
    if other is not None:
        raise _error("overlapping_leave", f"There is already {other.status} leave for {_days(other)}.", leave_id=other.id)
    leave = LeaveRequest(student_id=person.student_id, teacher_id=person.teacher_id, staff_id=person.staff_id, leave_type=leave_type,
                         start_date=start, end_date=end, reason=reason, status=PENDING, requested_at=app_now())
    db.add(leave)
    await db.flush()
    return leave


async def decide(db, leave_id: int, *, approve: bool, note: Optional[str], actor: User) -> tuple[LeaveRequest, int]:
    """Approve or reject a request. Returns it with the number of absences that became excused."""
    leave = await _locked(db, leave_id)
    if leave.status != PENDING:
        raise _error("not_pending", f"This request is already {leave.status}.", status=leave.status)
    if not approve and not note:
        raise _error("reason_required", "Say why the request is rejected.", 422)
    leave.status = APPROVED if approve else REJECTED
    leave.decided_by, leave.decided_at, leave.decision_note = actor.id, app_now(), note
    await db.flush()
    excused = await apply_leave(db, leave=leave, actor=actor) if approve and leave.student_id else 0
    await _tell_requester(db, leave, actor, f"Leave {leave.status}",
                          f"Your leave for {_days(leave)} was {leave.status}." + (f" {note}" if note else ""))
    return leave, excused


async def cancel(db, leave_id: int, *, reason: str, actor: User) -> tuple[LeaveRequest, int]:
    """An admin takes approved leave back; what it excused counts as absent again."""
    leave = await _locked(db, leave_id)
    if leave.status != APPROVED:
        raise _error("not_approved", "Only approved leave can be cancelled.", status=leave.status)
    changed = await _cancel(db, leave, actor, reason)
    await _tell_requester(db, leave, actor, "Leave cancelled", f"Your leave for {_days(leave)} was cancelled. {reason}")
    return leave, changed


async def withdraw(db, person: Person, leave_id: int) -> LeaveRequest:
    """The person takes back a request, or approved leave that hasn't started."""
    leave = await _locked(db, leave_id, person.mine)
    if leave.status not in (PENDING, APPROVED):
        raise _error("not_open", f"This request is already {leave.status}.", status=leave.status)
    if not _can_withdraw(leave):
        raise _error("leave_started", "This leave has already started. Ask the administration to change it.")
    await _cancel(db, leave, person.user, None)
    return leave


def _can_withdraw(leave: LeaveRequest) -> bool:
    return leave.status == PENDING or (leave.status == APPROVED and leave.start_date > app_today())


async def _cancel(db, leave: LeaveRequest, actor: User, reason: Optional[str]) -> int:
    approved = leave.status == APPROVED
    leave.status, leave.cancelled_by, leave.cancelled_at, leave.cancellation_reason = CANCELLED, actor.id, app_now(), reason
    await db.flush()
    return await apply_leave(db, leave=leave, actor=actor) if approved and leave.student_id else 0


async def _tell_requester(db, leave: LeaveRequest, actor: User, title: str, message: str) -> None:
    profile, page = ((Student, "/student/leave") if leave.student_id else (Teacher, "/teacher/leave") if leave.teacher_id
                     else (Staff, "/app/employment"))
    user_id = (await db.execute(select(profile.user_id).where(
        profile.id == (leave.student_id or leave.teacher_id or leave.staff_id)))).scalar()
    if user_id:
        await _tell(db, [user_id], actor, title, message, page)


async def _tell(db, user_ids, actor: User, title: str, message: str, action_url: str) -> None:
    for user_id in user_ids:
        db.add(EnhancedNotification(
            title=title, message=message, type=NotificationType.info, priority=NotificationPriority.high,
            scope=NotificationScope.individual, target_user_id=user_id, sender_id=actor.id,
            sender_name=actor.full_name or actor.email, action_url=action_url, is_active=True))
    await db.flush()


# ============================================================================ reading


def to_dict(leave: LeaveRequest) -> dict[str, Any]:
    return {
        "id": leave.id, "leave_type": leave.leave_type, "start_date": leave.start_date, "end_date": leave.end_date,
        "days": (leave.end_date - leave.start_date).days + 1, "reason": leave.reason, "status": leave.status,
        "requested_at": leave.requested_at, "decided_at": leave.decided_at, "decision_note": leave.decision_note,
        "cancelled_at": leave.cancelled_at, "cancellation_reason": leave.cancellation_reason,
    }


async def list_mine(db, person: Person, *, skip: int, limit: int) -> dict[str, Any]:
    total = (await db.execute(select(func.count()).select_from(LeaveRequest).where(person.mine))).scalar()
    rows = (await db.execute(select(LeaveRequest).where(person.mine).order_by(LeaveRequest.start_date.desc(), LeaveRequest.id.desc())
                             .offset(skip).limit(limit))).scalars()
    today = app_today()
    extra = {"balance": await leave_balance.balance(db, person.mine, today.year)} if person.teacher_id else {}
    return {**extra, "total": total, "earliest_start": today - timedelta(days=MAX_DAYS_BACK),
            "latest_start": today + timedelta(days=MAX_DAYS_AHEAD), "max_days": MAX_DAYS,
            "requests": [{**to_dict(leave), "can_withdraw": _can_withdraw(leave)} for leave in rows]}


def _people():
    """Leave requests with the person who asked."""
    su, tu, ou = aliased(User), aliased(User), aliased(User)
    q = (select(LeaveRequest, func.coalesce(su.full_name, tu.full_name, ou.full_name, Staff.full_name).label("name"),
                func.coalesce(Student.student_id, Teacher.teacher_id, Staff.number).label("code"),
                Student.semester.label("semester"), Faculty.name.label("faculty_name"))
         .outerjoin(Student, Student.id == LeaveRequest.student_id).outerjoin(su, su.id == Student.user_id)
         .outerjoin(Teacher, Teacher.id == LeaveRequest.teacher_id).outerjoin(tu, tu.id == Teacher.user_id)
         .outerjoin(Staff, Staff.id == LeaveRequest.staff_id).outerjoin(ou, ou.id == Staff.user_id)
         .outerjoin(Faculty, Faculty.id == func.coalesce(Student.faculty_id, Teacher.faculty_id)))
    return q, (su.full_name, tu.full_name, ou.full_name, Staff.full_name, Student.student_id, Teacher.teacher_id, Staff.number)


def _row(row) -> dict[str, Any]:
    leave = row.LeaveRequest
    return {**to_dict(leave), "role": "student" if leave.student_id else "teacher" if leave.teacher_id else "staff", "name": row.name, "code": row.code,
            "semester": row.semester, "faculty_name": row.faculty_name}


async def list_all(db, *, status: Optional[str], role: Optional[str], search: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    q, names = _people()
    if status:
        q = q.where(LeaveRequest.status == status)
    if role:
        q = q.where({"student": LeaveRequest.student_id, "teacher": LeaveRequest.teacher_id, "staff": LeaveRequest.staff_id}[role].isnot(None))
    if search:
        q = q.where(or_(*[name.icontains(search, autoescape=True) for name in names]))
    # Waiting requests by urgency, the rest newest first
    order = [LeaveRequest.start_date, LeaveRequest.id] if status == PENDING else [LeaveRequest.requested_at.desc(), LeaveRequest.id.desc()]
    total = (await db.execute(select(func.count()).select_from(q.order_by(None).subquery()))).scalar()
    pending = (await db.execute(select(func.count()).select_from(LeaveRequest).where(LeaveRequest.status == PENDING))).scalar()
    rows = (await db.execute(q.order_by(*order).offset(skip).limit(limit))).all()
    return {"total": total, "pending": pending, "requests": [_row(r) for r in rows]}


async def view(db, leave_id: int) -> dict[str, Any]:
    """A request with what a decision needs: earlier leave, and the absences or classes it touches."""
    row = (await db.execute(_people()[0].where(LeaveRequest.id == leave_id))).first()
    if row is None:
        raise not_found("leave_request")
    leave: LeaveRequest = row.LeaveRequest
    actors = dict((await db.execute(select(User.id, User.full_name).where(
        User.id.in_([i for i in (leave.decided_by, leave.cancelled_by) if i])))).tuples().all())
    same = Person(None, leave.student_id, leave.teacher_id, leave.staff_id).mine
    earlier = (await db.execute(select(LeaveRequest).where(same, LeaveRequest.id != leave.id)
                                .order_by(LeaveRequest.start_date.desc()).limit(5))).scalars()
    out = {**_row(row), "decided_by": actors.get(leave.decided_by), "cancelled_by": actors.get(leave.cancelled_by),
           "other_requests": [{k: v for k, v in to_dict(o).items() if k in ("id", "leave_type", "start_date", "end_date", "days", "status")}
                              for o in earlier]}
    if leave.student_id:
        r = AttendanceRecord
        counts = (await db.execute(select(
            func.count().filter(r.status == AttendanceStatus.absent, r.excluded_from_metrics.is_(False)),
            func.count().filter(r.leave_request_id == leave.id),
        ).where(r.student_id == leave.student_id, r.date.between(leave.start_date, leave.end_date), r.session_id.isnot(None)))).one()
        return {**out, "absences": counts[0], "excused": counts[1]}
    out.update(await leave_balance.cost(db, leave), balance=await leave_balance.balance(db, same, leave.start_date.year))
    if leave.staff_id:
        return out
    classes = await _classes(db, leave)
    return {**out, "class_count": len(classes), "classes": classes[:CLASSES_SHOWN]}


async def _classes(db, leave: LeaveRequest) -> list[dict[str, Any]]:
    """Classes of the teacher during the leave: the sessions that exist, then the timetable."""
    start, end = leave.start_date, leave.end_date
    sessions = (await db.execute(select(ClassSession).where(
        ClassSession.teacher_id == leave.teacher_id, ClassSession.session_date.between(start, end)))).scalars().all()
    terms = [t for t in await load_terms(db) if t.start_date <= end and t.end_date >= start]
    slots = [s for s in await load_schedules(db, term_ids=[t.id for t in terms]) if s.teacher_id == leave.teacher_id]
    policy, events = await get_attendance_policy(db), await load_events(db, start, end)
    made = {(s.schedule_id, s.session_date) for s in sessions}
    expected = [e for d in daterange(start, end) for e in compute_expected_sessions(d, slots, terms, events, policy)
                if not e.is_cancelled and (e.schedule_id, d) not in made]
    found = [(c, getattr(c, "status", "scheduled")) for c in (*sessions, *expected)]
    subjects = dict((await db.execute(select(Subject.id, Subject.name).where(in_ids(Subject.id, {c.subject_id for c, _ in found})))).tuples().all())
    faculties = dict((await db.execute(select(Faculty.id, Faculty.name).where(in_ids(Faculty.id, {c.faculty_id for c, _ in found})))).tuples().all())
    return [{"date": c.session_date, "start_time": f"{c.start_time:%H:%M}", "end_time": f"{c.end_time:%H:%M}",
             "subject_name": subjects.get(c.subject_id), "faculty_name": faculties.get(c.faculty_id), "semester": c.semester,
             "status": str(status)}
            for c, status in sorted(found, key=lambda f: (f[0].session_date, f[0].start_time))]
