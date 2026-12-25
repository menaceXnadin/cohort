"""The change log: who changed people, settings, terms, timetables and events.

ORM changes to the models in ``TRACKED`` are recorded automatically, in the same transaction, by a
session listener, so routes don't have to remember. Only two things need a call:

* ``delete_rows`` instead of a Core ``DELETE`` (Core statements bypass the ORM);
* ``record`` for events that aren't a row change (a reset link was issued).

``get_current_user`` names the actor with ``set_actor``; without one the actor is "System".
Passwords and face data are never written here; of salaries and private details only that they changed.
"""
from __future__ import annotations

import enum
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Callable, Mapping, NamedTuple, Optional

from sqlalchemy import delete, event, insert, inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models import (
    AcademicEvent, Admin, AdmissionPlace, AdmissionRound, Application, Assignment, AssignmentMark, AttendanceThreshold, Book, BookCopy, ClassSchedule, CourseMaterial, Exam, ExamDecision, ExamRoom, ExamRoomBooking, Faculty, Fee, FeeCharge, FeePayment,
    GuardianLink, Hostel, HostelBill, HostelRoom, HostelStay, PayExtra, PayRun, ResultSheet, SemesterConfiguration, Staff, StaffContract,
    Student, StudentResult, Subject, SubjectRetake, SystemSetting, Teacher, User,
)
from app.models.audit import AuditLog
from app.models.calendar import EventSession

SYSTEM = "System"
MAX_VALUE_CHARS = 500
_ACTOR_KEY = "audit_actor"

# Bookkeeping columns, derived values, and data that must not be copied out of its own table.
_IGNORED = {"id", "created_at", "updated_at", "updated_by", "created_by", "is_current", "face_encoding",
            "face_enrollment_status", "face_registered_at", "face_model", "face_consent_at", "audit_name", "stored_name",
            # Results: calculated from the marks when a sheet is published
            "percentage", "letter", "grade_points", "passed", "rules", "sheet_id",
            "marked_by", "marked_at", "submitted_by", "decided_by", "decided_at", "submitted_at", "published_by", "published_at",
            "received_by", "request_id", "cancelled_by", "ended_by", "finished_by", "finished_at"}
# Logged as "changed", without the value: not everybody who reads the log may know it.
_PRIVATE = {"basic_salary", "pay_items", "pay_amount", "pan_number", "bank_name", "bank_account", "home_address", "emergency_contact"}
_PASSWORD = "hashed_password"


class Tracked(NamedTuple):
    entity_type: str
    noun: str
    name: Callable[[Mapping[str, Any]], Any]


def _slot_name(row: Mapping[str, Any]) -> str:
    day = getattr(row.get("day_of_week"), "name", row.get("day_of_week"))
    start, end = row.get("start_time"), row.get("end_time")
    hours = f"{start:%H:%M}-{end:%H:%M}" if start and end else ""
    return f"{str(day or '').capitalize()} {hours}, semester {row.get('semester')}"


def _person(row: Mapping[str, Any], code: str) -> str:
    return f"{row['name']} ({row.get(code)})" if row.get("name") else str(row.get(code))


TRACKED: dict[type, Tracked] = {
    User: Tracked("user", "account", lambda r: r.get("email")),
    Student: Tracked("student", "student", lambda r: _person(r, "student_id")),
    Teacher: Tracked("teacher", "teacher", lambda r: _person(r, "teacher_id")),
    Admin: Tracked("admin", "administrator", lambda r: _person(r, "admin_id")),
    Faculty: Tracked("faculty", "faculty", lambda r: r.get("name")),
    Subject: Tracked("subject", "subject", lambda r: f"{r.get('name')} ({r.get('code')})"),
    ClassSchedule: Tracked("class_schedule", "timetable slot", _slot_name),
    SemesterConfiguration: Tracked("term", "term", lambda r: r.get("semester_name")),
    AcademicEvent: Tracked("academic_event", "calendar event", lambda r: r.get("title")),
    EventSession: Tracked("event_session", "event session", lambda r: r.get("title")),
    SystemSetting: Tracked("setting", "setting", lambda r: r.get("key")),
    # Their rows only hold ids, so the service names them (`audit_name`).
    ResultSheet: Tracked("result_sheet", "result sheet", lambda r: r.get("audit_name")),
    StudentResult: Tracked("student_result", "marks of", lambda r: r.get("audit_name")),
    SubjectRetake: Tracked("subject_retake", "retake of", lambda r: r.get("audit_name")),
    Exam: Tracked("exam", "exam", lambda r: r.get("audit_name")),
    ExamRoom: Tracked("exam_room", "exam room", lambda r: r.get("name")),
    ExamRoomBooking: Tracked("exam_room_booking", "exam room", lambda r: r.get("audit_name")),
    ExamDecision: Tracked("exam_decision", "exam permission of", lambda r: r.get("audit_name")),
    CourseMaterial: Tracked("course_material", "course material", lambda r: r.get("title")),
    Assignment: Tracked("assignment", "assignment", lambda r: r.get("title")),
    AssignmentMark: Tracked("assignment_mark", "assignment marks of", lambda r: r.get("audit_name")),
    Fee: Tracked("fee", "fee", lambda r: r.get("audit_name")),
    # Only those of one student; charging a class is one entry about its fee.
    FeeCharge: Tracked("fee_charge", "fee entry", lambda r: r.get("audit_name")),
    FeePayment: Tracked("fee_payment", "payment", lambda r: f"receipt {r.get('audit_name')}"),
    GuardianLink: Tracked("guardian_link", "guardian", lambda r: r.get("audit_name")),
    Book: Tracked("book", "book", lambda r: r.get("title")),
    # Loans aren't logged: the loan itself says who lent it and took it back.
    BookCopy: Tracked("book_copy", "copy", lambda r: r.get("audit_name")),
    Hostel: Tracked("hostel", "hostel", lambda r: r.get("name")),
    HostelRoom: Tracked("hostel_room", "hostel room", lambda r: r.get("audit_name")),
    HostelStay: Tracked("hostel_stay", "hostel place of", lambda r: r.get("audit_name")),
    # One entry for the whole month, not one per student
    HostelBill: Tracked("hostel_bill", "hostel fees of", lambda r: r.get("audit_name")),
    Staff: Tracked("staff", "staff record of", lambda r: r.get("audit_name")),
    StaffContract: Tracked("staff_contract", "contract of", lambda r: r.get("audit_name")),
    PayRun: Tracked("pay_run", "salaries of", lambda r: r.get("audit_name")),
    PayExtra: Tracked("pay_extra", "one-off pay of", lambda r: r.get("audit_name")),
    AdmissionRound: Tracked("admission_round", "admission round", lambda r: r.get("name")),
    AdmissionPlace: Tracked("admission_place", "places for", lambda r: r.get("audit_name")),
    # Applying isn't logged; what happens to the application is.
    Application: Tracked("application", "application of", lambda r: r.get("audit_name")),
    AttendanceThreshold: Tracked("attendance_threshold", "attendance band", lambda r: r.get("label") or r.get("name")),
}
ENTITY_TYPES = tuple(t.entity_type for t in TRACKED.values())
_VERBS = {"created": "Added", "updated": "Changed", "deleted": "Deleted", "deactivated": "Deactivated",
          "reactivated": "Reactivated", "password_changed": "Changed the password of",
          "reset_link_issued": "Issued a password reset link for",
          "charged": "Charged the class with", "charges_undone": "Took back the charges of"}
ACTIONS = tuple(_VERBS)


def set_actor(db: AsyncSession | Session, user: Optional[User] = None, *, name: Optional[str] = None) -> None:
    """Name who is behind the changes made through this session."""
    if user is None:
        db.info[_ACTOR_KEY] = {"actor_user_id": None, "actor_name": name or SYSTEM, "actor_role": None}
    else:
        db.info[_ACTOR_KEY] = {"actor_user_id": user.id, "actor_name": user.full_name[:255],
                               "actor_role": getattr(user.role, "value", user.role)}


def _json(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.name.lower()
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, list, dict)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    text = str(value)
    return text if len(text) <= MAX_VALUE_CHARS else text[:MAX_VALUE_CHARS] + "…"


def _entry(info: Mapping[str, Any], tracked: Tracked, action: str, row: Mapping[str, Any],
           changes: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    actor = info.get(_ACTOR_KEY) or {"actor_user_id": None, "actor_name": SYSTEM, "actor_role": None}
    verb = _VERBS[action]
    noun = "" if action in ("password_changed", "reset_link_issued") else f"{tracked.noun} "
    return {**actor, "action": action, "entity_type": tracked.entity_type, "entity_id": row.get("id"),
            "summary": f"{verb} {noun}{tracked.name(row)}", "changes": changes or None}


def _whole_row(row: Mapping[str, Any], side: str) -> dict[str, Any]:
    return {k: {side: _json(v)} for k, v in row.items()
            if k not in _IGNORED and k not in _PRIVATE and k != _PASSWORD and v is not None}


def _loaded(state) -> dict[str, Any]:
    """Column values already in memory (reading others would start a query inside the flush)."""
    row = {a.key: state.dict[a.key] for a in state.mapper.column_attrs if a.key in state.dict}
    if "audit_name" in state.dict:
        row["audit_name"] = state.dict["audit_name"]
    return row


def _update_entry(info: Mapping[str, Any], tracked: Tracked, state) -> Optional[dict[str, Any]]:
    changes: dict[str, Any] = {}
    password = False
    for attr in state.mapper.column_attrs:
        history = state.attrs[attr.key].history
        if attr.key in _IGNORED or not history.added:
            continue
        if attr.key == _PASSWORD:
            password = True
            continue
        if attr.key in _PRIVATE:
            changes[attr.key] = {"new": "changed"}
            continue
        # No old side when the column wasn't loaded before it was set.
        change = {"old": _json(history.deleted[0])} if history.deleted else {}
        changes[attr.key] = {**change, "new": _json(history.added[0])}
    if not changes and not password:
        return None
    action = "updated"
    if password and not changes:
        action = "password_changed"
    elif password:
        changes["password"] = {"new": "changed"}
    elif set(changes) == {"is_active"}:
        action = "reactivated" if changes["is_active"]["new"] else "deactivated"
    return _entry(info, tracked, action, _loaded(state), changes)


@event.listens_for(Session, "after_flush")
def _record_flush(session: Session, _flush_context) -> None:
    entries = []
    for obj in session.new:
        if tracked := TRACKED.get(type(obj)):
            row = _loaded(inspect(obj))
            entries.append(_entry(session.info, tracked, "created", row, _whole_row(row, "new")))
    for obj in session.dirty:
        if tracked := TRACKED.get(type(obj)):
            if entry := _update_entry(session.info, tracked, inspect(obj)):
                entries.append(entry)
    for obj in session.deleted:
        if tracked := TRACKED.get(type(obj)):
            row = _loaded(inspect(obj))
            entries.append(_entry(session.info, tracked, "deleted", row, _whole_row(row, "old")))
    if entries:
        session.connection().execute(insert(AuditLog), entries)


async def record(db: AsyncSession, action: str, obj: Any) -> None:
    """Log an event about ``obj`` that isn't a change to its row. The caller commits."""
    entry = _entry(db.info, TRACKED[type(obj)], action, _loaded(inspect(obj)))
    await db.execute(insert(AuditLog), [entry])


async def delete_rows(db: AsyncSession, model: type, *where: Any) -> int:
    """``DELETE`` without ORM cascades, logging every deleted row. The caller commits."""
    columns = [getattr(model, a.key) for a in inspect(model).column_attrs]
    rows = (await db.execute(
        delete(model).where(*where).returning(*columns).execution_options(synchronize_session=False)
    )).mappings().all()
    if rows:
        await db.execute(insert(AuditLog), [
            _entry(db.info, TRACKED[model], "deleted", row, _whole_row(row, "old")) for row in rows
        ])
    return len(rows)


__all__ = ["ACTIONS", "ENTITY_TYPES", "SYSTEM", "TRACKED", "delete_rows", "record", "set_actor"]
