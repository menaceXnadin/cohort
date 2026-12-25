"""Admissions (DOMAIN_RULES §15): people apply without an account, the office decides, and an
accepted applicant becomes a student with what they filled in.

The only writer of ``admission_*``, ``applications`` and ``application_files``. Flushes; the caller commits.
"""
from __future__ import annotations

import re
import secrets
from datetime import date, timedelta
from typing import Any, BinaryIO, NamedTuple, Optional, Sequence

from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.exc import IntegrityError

from app.core.clock import app_now, app_today, utc_now
from app.models import (
    AdmissionPlace, AdmissionRound, Application, ApplicationFile, Faculty, PublicRequest, Student, User,
)
from app.services import audit_log, class_content, email_outbox, student_import, student_photos
from app.services.auth_sessions import SETUP_LINK_LIFETIME
from app.services.domain_errors import DomainError, conflict, invalid, not_found

FOLDER = "applications"
FILE_TYPES = ("pdf", "jpg", "jpeg", "png")
MAX_FILES = 4  # with the photo it stays under Caddy's limit of 30 MB a request
MAX_FILE_SIZE = 5 * 1024 * 1024
#: What a file of each type starts with, so nothing else is stored under these names.
_STARTS = {"pdf": b"%PDF-", "jpg": b"\xff\xd8\xff", "jpeg": b"\xff\xd8\xff", "png": b"\x89PNG\r\n\x1a\n"}

STATUSES = ("submitted", "waitlisted", "accepted", "rejected", "withdrawn", "enrolled")
DECISIONS = ("accepted", "waitlisted", "rejected")
_TAKES_A_SEAT = ("accepted", "enrolled")

#: Requests of one address in ``LIMIT_WINDOW``. A school's computer room shares one address.
LIMIT_WINDOW = timedelta(hours=1)
LIMITS = {"apply": 40, "status": 30}
_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without 0/O and 1/I


class RoundValues(NamedTuple):
    name: str
    opens_on: date
    closes_on: date
    starts_on: date
    instructions: Optional[str]
    places: dict[int, Optional[int]]  # faculty -> seats


class Person(NamedTuple):
    """What an applicant fills in; the names are the columns."""
    full_name: str
    email: str
    phone_number: str
    date_of_birth: date
    address: str
    guardian_name: str
    guardian_phone: str
    school: str
    qualification: str
    grade: str
    completed_year: int


# ---------------------------------------------------------------------------- public requests


async def limit_requests(db, kind: str, ip: str) -> None:
    """429 when this address already sent too many requests of this kind."""
    since = utc_now() - LIMIT_WINDOW
    sent = (await db.execute(select(func.count(PublicRequest.id)).where(
        PublicRequest.ip_address == ip, PublicRequest.kind == kind, PublicRequest.created_at > since))).scalar_one()
    if sent >= LIMITS[kind]:
        raise DomainError("too_many_requests", "Too many tries from your network. Try again in an hour.", http_status=429)


async def count_request(db, kind: str, ip: str) -> None:
    db.add(PublicRequest(kind=kind, ip_address=ip, created_at=utc_now()))
    await db.commit()  # counts even when the request is refused


async def purge(db) -> None:
    """Forget old addresses (called by the scheduler)."""
    await db.execute(delete(PublicRequest).where(PublicRequest.created_at < utc_now() - timedelta(days=1)))
    await db.commit()


# ---------------------------------------------------------------------------- rounds


async def _places(db, round_ids: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list] = {i: [] for i in round_ids}
    a, p = Application, AdmissionPlace
    taken = select(func.count(a.id)).where(a.round_id == p.round_id, a.faculty_id == p.faculty_id,
                                           a.status.in_(_TAKES_A_SEAT)).correlate(p).scalar_subquery()
    for place, name, n in (await db.execute(
            select(p, Faculty.name, taken).join(Faculty, Faculty.id == p.faculty_id).where(p.round_id.in_(round_ids))
            .order_by(Faculty.name))).all():
        out[place.round_id].append({"faculty_id": place.faculty_id, "faculty_name": name, "seats": place.seats, "taken": n})
    return out


def _round_view(row: AdmissionRound) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "opens_on": row.opens_on, "closes_on": row.closes_on,
            "starts_on": row.starts_on, "instructions": row.instructions}


async def open_rounds(db) -> dict[str, Any]:
    """What the public form offers today, and when the next round opens."""
    today, r = app_today(), AdmissionRound
    rows = (await db.execute(select(r).where(r.opens_on <= today, r.closes_on >= today).order_by(r.closes_on, r.id))).scalars().all()
    places = await _places(db, [row.id for row in rows])
    upcoming = (await db.execute(select(r).where(r.opens_on > today).order_by(r.opens_on, r.id).limit(1))).scalars().first()
    return {
        "rounds": [{**_round_view(row), "faculties": [{"id": p["faculty_id"], "name": p["faculty_name"]} for p in places[row.id]]}
                   for row in rows],
        "next": {"name": upcoming.name, "opens_on": upcoming.opens_on} if upcoming else None,
        "file_types": list(FILE_TYPES), "max_files": MAX_FILES, "max_file_size": MAX_FILE_SIZE,
    }


async def list_rounds(db, *, skip: int, limit: int) -> dict[str, Any]:
    """Newest first, with how many applications have each status."""
    today, r = app_today(), AdmissionRound
    total = (await db.execute(select(func.count(r.id)))).scalar_one()
    rows = (await db.execute(select(r).order_by(r.opens_on.desc(), r.id.desc()).offset(skip).limit(limit))).scalars().all()
    ids = [row.id for row in rows]
    places, counts = await _places(db, ids), {i: dict.fromkeys(STATUSES, 0) for i in ids}
    for round_id, status, n in (await db.execute(
            select(Application.round_id, Application.status, func.count(Application.id))
            .where(Application.round_id.in_(ids)).group_by(Application.round_id, Application.status))).all():
        counts[round_id][status] = n
    return {"total": total, "rounds": [
        {**_round_view(row), "state": "upcoming" if row.opens_on > today else "open" if row.closes_on >= today else "closed",
         "faculties": places[row.id], "counts": counts[row.id]} for row in rows]}


async def save_round(db, round_id: Optional[int], values: RoundValues, actor: User) -> AdmissionRound:
    if values.closes_on < values.opens_on:
        raise invalid("invalid_dates", "The last day to apply is before the first one")
    if values.starts_on < values.opens_on:
        raise invalid("invalid_dates", "Studies can't start before people can apply")
    known = set((await db.execute(select(Faculty.id).where(Faculty.id.in_(values.places)))).scalars())
    if not values.places or known != set(values.places):
        raise invalid("unknown_faculty", "Choose at least one faculty from the list")
    if round_id is None:
        row = AdmissionRound(created_by=actor.id)
        db.add(row)
    else:
        row = await db.get(AdmissionRound, round_id, with_for_update=True)
        if row is None:
            raise not_found("admission_round")
        used = set((await db.execute(select(Application.faculty_id).where(Application.round_id == round_id).distinct())).scalars())
        if used - known:
            raise conflict("faculty_has_applications", "People already applied to a faculty you took out. Put it back.")
    for name in ("name", "opens_on", "closes_on", "starts_on", "instructions"):
        setattr(row, name, getattr(values, name))
    try:
        await db.flush()
    except IntegrityError:
        raise conflict("round_exists", f"There is already a round named {values.name}.") from None
    old = {p.faculty_id: p for p in (await db.execute(
        select(AdmissionPlace).where(AdmissionPlace.round_id == row.id))).scalars()}
    names = dict((await db.execute(select(Faculty.id, Faculty.name).where(Faculty.id.in_(known | set(old))))).tuples().all())
    for faculty_id, place in old.items():
        place.audit_name = f"{names[faculty_id]} in {row.name}"
        if faculty_id not in known:
            await db.delete(place)
    for faculty_id, seats in values.places.items():
        if faculty_id in old:
            old[faculty_id].seats = seats
        else:
            place = AdmissionPlace(round_id=row.id, faculty_id=faculty_id, seats=seats)
            place.audit_name = f"{names[faculty_id]} in {row.name}"
            db.add(place)
    await db.flush()
    return row


async def delete_round(db, round_id: int) -> None:
    row = await db.get(AdmissionRound, round_id, with_for_update=True)
    if row is None:
        raise not_found("admission_round")
    if (await db.execute(select(Application.id).where(Application.round_id == round_id).limit(1))).first():
        raise conflict("round_has_applications", "People applied in this round, so it can't be deleted. Close it by changing its last day.")
    await db.delete(row)
    await db.flush()


# ---------------------------------------------------------------------------- applying


def check_file(name: Optional[str], content: BinaryIO, size: int) -> None:
    """A document must be a small PDF or picture, and really be one."""
    extension = (name or "").rpartition(".")[2].lower()
    if extension not in FILE_TYPES:
        raise invalid("file_type_not_allowed", f"{name}: use a PDF, JPG or PNG file")
    if size > MAX_FILE_SIZE:
        raise DomainError("file_too_large", f"{name} is larger than {MAX_FILE_SIZE // 1048576} MB", http_status=413)
    start = content.read(16)
    content.seek(0)
    if not start.startswith(_STARTS[extension]):
        raise invalid("file_unreadable", f"{name} can't be read. Save it as a PDF, JPG or PNG file again")


async def _open_place(db, round_id: int, faculty_id: int) -> None:
    today, r = app_today(), AdmissionRound
    if (await db.execute(
            select(AdmissionPlace.id).join(r, r.id == AdmissionPlace.round_id)
            .where(r.id == round_id, AdmissionPlace.faculty_id == faculty_id, r.opens_on <= today, r.closes_on >= today)
            .with_for_update(read=True, key_share=True))).first() is None:
        raise conflict("applications_closed", "Applications for this faculty are closed.")


async def _refuse_second(db, round_id: int, email: str) -> None:
    if (await db.execute(select(Application.id).where(
            Application.round_id == round_id, Application.email == email, Application.status != "withdrawn"))).first():
        raise conflict("already_applied", "There is already an application with this email. Check its status with your reference.")


async def check_can_apply(db, round_id: int, faculty_id: int, person: Person) -> None:
    """Everything cheap, before files are stored and the photo is read."""
    today = app_today()
    if not date(1940, 1, 1) <= person.date_of_birth <= today - timedelta(days=365 * 14):
        raise invalid("invalid_date_of_birth", "Check the date of birth")
    if not 1960 <= person.completed_year <= today.year + 1:
        raise invalid("invalid_year", "Check the year you finished school")
    await _open_place(db, round_id, faculty_id)
    await _refuse_second(db, round_id, person.email)


async def apply(db, round_id: int, faculty_id: int, person: Person, *, photo: bytes, files: Sequence[dict[str, Any]]) -> str:
    """Save an application; the reference the applicant needs to look it up."""
    await _open_place(db, round_id, faculty_id)  # again: checking the photo took a while
    await _refuse_second(db, round_id, person.email)
    code = "".join(secrets.choice(_LETTERS) for _ in range(10))
    reference = f"{code[:5]}-{code[5:]}"
    try:
        # Core, not the ORM: the change log would otherwise get a copy of all of it.
        application_id = (await db.execute(insert(Application).values(
            reference=reference, round_id=round_id, faculty_id=faculty_id, photo=photo, status="submitted",
            submitted_at=utc_now(), **person._asdict()).returning(Application.id))).scalar_one()
    except IntegrityError:
        raise conflict("already_applied", "There is already an application with this email.") from None
    if files:
        await db.execute(insert(ApplicationFile), [{**f, "application_id": application_id} for f in files])
    await email_outbox.enqueue_application(db, email_outbox.APPLICATION_RECEIVED, application_id)
    return reference


async def _own(db, reference: str, email: str, *, lock: bool = False) -> Application:
    code = re.sub(r"[^A-Z0-9]", "", reference.upper())
    stmt = select(Application).where(Application.reference == f"{code[:5]}-{code[5:]}", Application.email == email)
    row = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if row is None:
        raise DomainError("application_not_found", "No application has this reference and email.", http_status=404)
    return row


async def status_of(db, reference: str, email: str) -> dict[str, Any]:
    row = await _own(db, reference, email)
    round_ = await db.get(AdmissionRound, row.round_id)
    faculty = await db.get(Faculty, row.faculty_id)
    number = (await db.execute(select(Student.student_id).where(Student.id == row.student_id))).scalar() if row.student_id else None
    return {"reference": row.reference, "full_name": row.full_name, "round_name": round_.name, "faculty_name": faculty.name,
            "starts_on": round_.starts_on, "status": row.status, "note": row.decision_note, "submitted_at": row.submitted_at,
            "decided_at": row.decided_at, "student_number": number,
            "can_withdraw": row.status not in ("withdrawn", "enrolled", "rejected")}


async def withdraw(db, reference: str, email: str) -> None:
    row = await _own(db, reference, email, lock=True)
    if row.status in ("withdrawn", "enrolled", "rejected"):
        raise conflict("cannot_withdraw", "This application can't be withdrawn any more.")
    audit_log.set_actor(db, name="Applicant")
    row.audit_name = f"{row.full_name} ({row.reference})"
    row.status = "withdrawn"
    await db.flush()


# ---------------------------------------------------------------------------- the office


def _list_view(row: Application, faculty: str) -> dict[str, Any]:
    return {"id": row.id, "reference": row.reference, "full_name": row.full_name, "email": row.email,
            "faculty_id": row.faculty_id, "faculty_name": faculty, "qualification": row.qualification, "grade": row.grade,
            "status": row.status, "submitted_at": row.submitted_at}


async def list_applications(db, round_id: int, *, faculty_id: Optional[int], status: Optional[str], search: Optional[str],
                            skip: int, limit: int) -> dict[str, Any]:
    """Oldest first: who applied first is seen first."""
    a = Application
    where = [a.round_id == round_id]
    if faculty_id is not None:
        where.append(a.faculty_id == faculty_id)
    if status:
        where.append(a.status == status)
    if search:
        where.append(or_(*(c.icontains(search, autoescape=True) for c in (a.full_name, a.email, a.reference))))
    total = (await db.execute(select(func.count(a.id)).where(*where))).scalar_one()
    rows = (await db.execute(select(a, Faculty.name).join(Faculty, Faculty.id == a.faculty_id).where(*where)
                             .order_by(a.submitted_at, a.id).offset(skip).limit(limit))).all()
    return {"total": total, "applications": [_list_view(row, name) for row, name in rows]}


async def _application(db, application_id: int, *, lock: bool = False) -> Application:
    stmt = select(Application).where(Application.id == application_id)
    row = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if row is None:
        raise not_found("application")
    row.audit_name = f"{row.full_name} ({row.reference})"
    return row


async def application(db, application_id: int) -> dict[str, Any]:
    row = await _application(db, application_id)
    faculty = await db.get(Faculty, row.faculty_id)
    place = next((p for p in (await _places(db, [row.round_id]))[row.round_id] if p["faculty_id"] == row.faculty_id), None)
    decided_by = (await db.execute(select(User.full_name).where(User.id == row.decided_by))).scalar()
    files = (await db.execute(select(ApplicationFile).where(ApplicationFile.application_id == row.id).order_by(ApplicationFile.id))).scalars()
    account = (await db.execute(select(User.id).where(func.lower(User.email) == row.email))).first()
    number = (await db.execute(select(Student.student_id).where(Student.id == row.student_id))).scalar() if row.student_id else None
    return {
        **_list_view(row, faculty.name), **{f: getattr(row, f) for f in Person._fields}, "decision_note": row.decision_note,
        "decided_by": decided_by, "decided_at": row.decided_at, "student_id": row.student_id, "student_number": number,
        "seats": place["seats"] if place else None, "taken": place["taken"] if place else 0,
        "emails_applicant": email_outbox.enabled(), "email_in_use": account is not None and row.status != "enrolled",
        "files": [{"id": f.id, "file_name": f.file_name, "size_bytes": f.size_bytes} for f in files],
    }


async def photo_of(db, application_id: int) -> bytes:
    photo = (await db.execute(select(Application.photo).where(Application.id == application_id))).scalar()
    if photo is None:
        raise not_found("application")
    return photo


async def file_of(db, file_id: int):
    row = await db.get(ApplicationFile, file_id)
    if row is None:
        raise not_found("file")
    return await class_content.stored_file(FOLDER, row.stored_name), row.file_name


async def decide(db, application_id: int, actor: User, *, decision: str, note: Optional[str], over_seats: bool) -> Application:
    """Accept, put on the waiting list or reject. It can be changed until the person is a student."""
    row = await _application(db, application_id, lock=True)
    if row.status in ("withdrawn", "enrolled"):
        raise conflict("not_open", f"This application is {row.status}, so it can't be decided any more.")
    if decision == "rejected" and not note:
        raise invalid("note_required", "Write why. The applicant reads it.")
    if decision == "accepted" and row.status != "accepted":
        # Locked, so two people can't both give away the last seat.
        place = (await db.execute(select(AdmissionPlace).where(
            AdmissionPlace.round_id == row.round_id, AdmissionPlace.faculty_id == row.faculty_id).with_for_update())).scalar_one_or_none()
        taken = (await db.execute(select(func.count(Application.id)).where(
            Application.round_id == row.round_id, Application.faculty_id == row.faculty_id,
            Application.status.in_(_TAKES_A_SEAT)))).scalar_one()
        if place and place.seats is not None and taken >= place.seats and not over_seats:
            raise conflict("no_seats_left", "The only seat is taken." if place.seats == 1 else f"All {place.seats} seats are taken.", seats=place.seats, taken=taken)
    if (decision, note) != (row.status, row.decision_note):
        await email_outbox.enqueue_application(db, email_outbox.APPLICATION_DECIDED, row.id)
    row.status, row.decision_note, row.decided_by, row.decided_at = decision, note, actor.id, app_now()
    await db.flush()
    return row


async def enroll(db, application_id: int, actor: User) -> dict[str, Any]:
    """Make an accepted applicant a student of the first semester, with their photo and a link to set a password."""
    row = await _application(db, application_id)
    if row.status != "accepted":
        raise conflict("not_accepted", "Only an accepted applicant can become a student.")
    # Before anything is locked: it ends the transaction while the face engine works.
    photo = await student_photos.check(db, student_photos.as_frame(await photo_of(db, application_id)))
    await db.refresh(row, with_for_update=True)
    if row.status != "accepted":
        raise conflict("not_accepted", "Only an accepted applicant can become a student.")
    if (await db.execute(select(User.id).where(func.lower(User.email) == row.email))).first():
        raise conflict("email_in_use", f"{row.email} already has an account in Cohort.")
    round_, faculty = await db.get(AdmissionRound, row.round_id), await db.get(Faculty, row.faculty_id)
    try:
        [(student, setup_url)] = await student_import.create(db, [student_import.Row(
            line=1, full_name=row.full_name, email=row.email, faculty=faculty, semester=1, batch=round_.starts_on.year,
            student_id=None, phone_number=row.phone_number, emergency_contact=row.guardian_phone, enrolled_on=round_.starts_on)])
    except IntegrityError:
        raise conflict("students_changed", "Another student was added at the same moment. Try again.") from None
    await student_photos.save(db, student, photo, actor)
    row.status, row.student_id = "enrolled", student.id
    row.audit_name = f"{row.full_name} ({row.reference})"
    await db.flush()
    return {"student_id": student.id, "student_number": student.student_id, "full_name": row.full_name, "email": row.email,
            "faculty_name": faculty.name, "setup_url": setup_url, "link_expires_at": utc_now() + SETUP_LINK_LIFETIME}


__all__ = ["DECISIONS", "FOLDER", "MAX_FILES", "Person", "RoundValues", "STATUSES", "application", "apply", "check_can_apply",
           "check_file", "count_request", "decide", "delete_round", "enroll", "file_of", "limit_requests", "list_applications",
           "list_rounds", "open_rounds", "photo_of", "purge", "save_round", "status_of", "withdraw"]
