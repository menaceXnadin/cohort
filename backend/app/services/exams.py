"""Exams (DOMAIN_RULES §10b): the timetable, rooms, seats and who may sit.

The only writer of the ``exam*`` tables. Changes to a term's exams lock the term row, so two
administrators can't give away the same seat. Functions flush at most; the caller commits.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, time
from typing import Any, Iterable, NamedTuple, Optional, Sequence

from sqlalchemy import and_, delete, func, insert, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.core.clock import app_now, app_today
from app.core.sql_utils import in_ids
from app.models import (
    ClassSchedule, EnhancedNotification, Exam, ExamDecision, ExamRoom, ExamRoomBooking, ExamSeat, Faculty,
    NotificationPriority, NotificationScope, NotificationType, SemesterConfiguration, Student, Subject, SubjectRetake,
    Teacher, User,
)
from app.services.attendance_metrics import compute_students_by_subject
from app.services.attendance_policy import get_attendance_policy
from app.services.class_sessions import roster_conditions
from app.services.cohort_history import load_stays
from app.services.domain_errors import DomainError, not_found
from app.services.instructional_calendar import load_events
from app.services.results import ClassKey, Viewer
from app.services.term_service import get_reporting_term, get_timetable_term, load_terms

DRAFT, PUBLISHED = "draft", "published"
NOT_SCHEDULED = "not_scheduled"


class RoomChoice(NamedTuple):
    room_id: int
    invigilator_id: Optional[int]


def _error(code: str, message: str, http_status: int = 409, **details: Any) -> DomainError:
    return DomainError(code, message, http_status=http_status, details=details)


def _key(exam: Exam) -> ClassKey:
    return ClassKey(exam.term_id, exam.faculty_id, exam.semester, exam.subject_id)


def _at_the_same_time(day: date, start: time, end: time) -> list:
    return [Exam.exam_date == day, Exam.start_time < end, Exam.end_time > start]


def _started(day: date, start: time) -> bool:
    now = app_now()
    return (day, start) <= (now.date(), now.time())


def _when(day: date, start: time, end: time) -> str:
    return f"{day:%A, %B} {day.day}, {start:%H:%M}-{end:%H:%M}"


async def _lock_term(db, term_id: int) -> SemesterConfiguration:
    # NO KEY UPDATE: rows that only point at the term can still be written meanwhile
    term = (await db.execute(select(SemesterConfiguration).where(
        SemesterConfiguration.id == term_id, SemesterConfiguration.is_active.isnot(False)
    ).with_for_update(key_share=True))).scalars().first()
    if term is None:
        raise not_found("term")
    return term


async def _open(db, exam_id: int) -> tuple[Exam, SemesterConfiguration]:
    """An exam for changing it, with its term locked."""
    exam = await db.get(Exam, exam_id)
    if exam is None:
        raise not_found("exam")
    term = await _lock_term(db, exam.term_id)
    exam = await db.get(Exam, exam_id, populate_existing=True)
    if exam is None:
        raise not_found("exam")
    return exam, term


async def _label(db, exam: Exam) -> str:
    subject, faculty = await db.get(Subject, exam.subject_id), await db.get(Faculty, exam.faculty_id)
    return f"{subject.name}, {faculty.name} semester {exam.semester}"


# ------------------------------------------------------------------ rooms


async def list_rooms(db, *, day: Optional[date] = None, start: Optional[time] = None, end: Optional[time] = None,
                     exam_id: Optional[int] = None) -> list[dict[str, Any]]:
    """All rooms. With a time, ``free`` is how many seats other exams leave then."""
    taken: dict[int, int] = {}
    if day and start and end:
        taken = dict((await db.execute(
            select(ExamSeat.room_id, func.count()).join(Exam, Exam.id == ExamSeat.exam_id)
            .where(*_at_the_same_time(day, start, end), Exam.id != (exam_id or 0)).group_by(ExamSeat.room_id))).all())
    rooms = (await db.execute(select(ExamRoom).order_by(ExamRoom.name))).scalars()
    return [{"id": r.id, "name": r.name, "capacity": r.capacity, "is_active": r.is_active,
             "free": max(0, r.capacity - taken.get(r.id, 0))} for r in rooms]


async def save_room(db, room_id: Optional[int], *, name: str, capacity: int, is_active: bool) -> ExamRoom:
    if room_id is None:
        room = ExamRoom()
    else:
        room = (await db.execute(select(ExamRoom).where(ExamRoom.id == room_id)
                                 .with_for_update(key_share=True))).scalars().first()
        if room is None:
            raise not_found("room")
        highest = (await db.execute(
            select(func.max(ExamSeat.seat_no)).join(Exam, Exam.id == ExamSeat.exam_id)
            .where(ExamSeat.room_id == room_id, Exam.exam_date >= app_today()))).scalar() or 0
        if capacity < highest:
            raise _error("seats_in_use", f"Seat {highest} of this room is given to a student in an upcoming exam.")
    try:
        async with db.begin_nested():
            room.name, room.capacity, room.is_active = name, capacity, is_active
            db.add(room)
    except IntegrityError:
        raise _error("room_exists", f"There is already a room called {name}.")
    return room


async def delete_room(db, room_id: int) -> None:
    room = await db.get(ExamRoom, room_id)
    if room is None:
        raise not_found("room")
    try:
        async with db.begin_nested():
            await db.delete(room)
    except IntegrityError:
        raise _error("room_in_use", "Exams use this room. Turn it off instead, so it can't be chosen anymore.")


# ------------------------------------------------------------------ class lists and seats


async def _roster(db, exam: Exam, term: SemesterConfiguration) -> list[tuple[int, str, str, bool]]:
    """(id, number, name, retakes the subject), by student number: the class on the day of the exam (today
    before that) and the students retaking the subject with it. Nobody before the term starts, because
    the classes are only known then."""
    today = app_today()
    if term.start_date > today:
        return []
    in_class = and_(*roster_conditions(exam.faculty_id, exam.semester, min(exam.exam_date, today)))
    retaking = Student.id.in_(select(SubjectRetake.student_id).where(*_key(exam).matches(SubjectRetake)))
    rows = await db.execute(
        select(Student.id, Student.student_id, User.full_name, and_(retaking, ~in_class))
        .join(User, User.id == Student.user_id)
        .where(or_(in_class, and_(retaking, func.coalesce(User.is_active, True).is_(True))))
        .order_by(Student.student_id, Student.id))
    return [tuple(r) for r in rows.all()]


async def _seat(db, exam: Exam, term: SemesterConfiguration) -> None:
    """Give every student a seat. Seats that are still possible stay; the others are given again."""
    rooms = (await db.execute(
        select(ExamRoom).join(ExamRoomBooking, ExamRoomBooking.room_id == ExamRoom.id)
        .where(ExamRoomBooking.exam_id == exam.id).order_by(ExamRoom.name, ExamRoom.id)
        .with_for_update(of=ExamRoom, key_share=True).execution_options(populate_existing=True))).scalars().all()
    roster = [r[0] for r in await _roster(db, exam, term)] if rooms else []
    capacity = {r.id: r.capacity for r in rooms}
    taken = {(room_id, seat) for room_id, seat in (await db.execute(
        select(ExamSeat.room_id, ExamSeat.seat_no).join(Exam, Exam.id == ExamSeat.exam_id)
        .join(ExamRoomBooking, and_(ExamRoomBooking.room_id == ExamSeat.room_id, ExamRoomBooking.exam_id == exam.id))
        .where(Exam.id != exam.id, *_at_the_same_time(exam.exam_date, exam.start_time, exam.end_time)))).all()}

    waiting, stale = dict.fromkeys(roster), []
    for seat_id, student_id, room_id, seat_no in (await db.execute(
            select(ExamSeat.id, ExamSeat.student_id, ExamSeat.room_id, ExamSeat.seat_no)
            .where(ExamSeat.exam_id == exam.id))).all():
        if student_id in waiting and seat_no <= capacity.get(room_id, 0) and (room_id, seat_no) not in taken:
            taken.add((room_id, seat_no))
            del waiting[student_id]
        else:
            stale.append(seat_id)
    free = [(r.id, n) for r in rooms for n in range(1, r.capacity + 1) if (r.id, n) not in taken]
    if rooms and len(free) < len(waiting):
        have = len(roster) - len(waiting) + len(free)
        raise _error("not_enough_seats", f"{len(roster)} students sit this exam, but these rooms have only {have} free seats "
                                         "at that time.", students=len(roster), seats=have)
    if stale:
        await db.execute(delete(ExamSeat).where(ExamSeat.id.in_(stale)))  # at most one class
    if waiting:
        await db.execute(insert(ExamSeat), [
            {"exam_id": exam.id, "student_id": student_id, "room_id": room_id, "seat_no": seat_no}
            for student_id, (room_id, seat_no) in zip(waiting, free)])


async def fill_seats(db, exam_id: int) -> None:
    """Seat students who joined the class after the rooms were chosen."""
    exam, term = await _open(db, exam_id)
    if _started(exam.exam_date, exam.start_time):
        raise _error("exam_over", "This exam has already started.")
    if (await db.execute(select(ExamRoomBooking.id).where(ExamRoomBooking.exam_id == exam_id).limit(1))).first() is None:
        raise _error("no_rooms", "Choose a room for this exam first.")
    await _seat(db, exam, term)


# ------------------------------------------------------------------ timetable


async def _check_time(db, key: ClassKey, term: SemesterConfiguration, day: date, start: time, end: time) -> None:
    if end <= start:
        raise _error("invalid_time", "The exam has to end after it starts.", 400)
    if term.exam_week_start is None or term.exam_week_end is None:
        raise _error("no_exam_period", f"Set the exam period of {term.semester_name} first (Terms page).")
    if not term.exam_week_start <= day <= term.exam_week_end:
        raise _error("outside_exam_period", f"The exam period of {term.semester_name} is {term.exam_week_start} to "
                                            f"{term.exam_week_end}.", 400)
    if _started(day, start):
        raise _error("in_the_past", "That time has already passed.", 400)
    for event in await load_events(db, day, day):
        if (event.event_type == "holiday" and event.is_active and event.covers_date(day)
                and event.in_scope(key.faculty_id, key.subject_id) and event.overlaps_slot(start, end)):
            raise _error("holiday", f"{day} is a holiday: {event.title}.")
    clash = (await db.execute(
        select(Subject.name, Exam.start_time, Exam.end_time).join(Subject, Subject.id == Exam.subject_id)
        .where(*_at_the_same_time(day, start, end), Exam.term_id == key.term_id, Exam.faculty_id == key.faculty_id,
               Exam.semester == key.semester, Exam.subject_id != key.subject_id))).first()
    if clash:
        raise _error("class_busy", f"This class sits {clash[0]} from {clash[1]:%H:%M} to {clash[2]:%H:%M} that day.")


async def _check_rooms(db, exam: Exam, rooms: Sequence[RoomChoice], booked: Iterable[int]) -> None:
    ids, teachers = [r.room_id for r in rooms], [r.invigilator_id for r in rooms if r.invigilator_id]
    if len(set(ids)) < len(ids):
        raise _error("invalid_rooms", "A room is listed twice.", 400)
    if len(set(teachers)) < len(teachers):
        raise _error("invigilator_busy", "One teacher can't watch over two rooms at once.")
    found = {r.id: r for r in (await db.execute(select(ExamRoom).where(ExamRoom.id.in_(ids)))).scalars()}
    if len(found) < len(ids):
        raise not_found("room")
    off = [r.name for r in found.values() if not r.is_active and r.id not in booked]
    if off:
        raise _error("room_off", f"{off[0]} is turned off.")
    if not teachers:
        return
    active = set((await db.execute(select(Teacher.id).join(User, User.id == Teacher.user_id).where(
        Teacher.id.in_(teachers), func.coalesce(User.is_active, True).is_(True)))).scalars())
    if len(active) < len(teachers):
        raise not_found("teacher")
    b = ExamRoomBooking
    busy = (await db.execute(
        select(b.invigilator_id, b.room_id, Teacher.name, ExamRoom.name).join(Exam, Exam.id == b.exam_id)
        .join(Teacher, Teacher.id == b.invigilator_id).join(ExamRoom, ExamRoom.id == b.room_id)
        .where(b.invigilator_id.in_(teachers), Exam.id != exam.id,
               *_at_the_same_time(exam.exam_date, exam.start_time, exam.end_time)))).all()
    wanted = {r.invigilator_id: r.room_id for r in rooms}
    for teacher_id, room_id, teacher, room in busy:
        if wanted[teacher_id] != room_id:  # exams sharing a room can share its invigilator
            raise _error("invigilator_busy", f"{teacher} is already in {room} at that time.")


async def save(db, key: ClassKey, *, day: date, start: time, end: time, rooms: Sequence[RoomChoice], actor: User) -> Exam:
    """Schedule or change the exam of a class. Students of a published exam are told about a new time."""
    term = await _lock_term(db, key.term_id)
    exam = (await db.execute(select(Exam).where(*key.matches(Exam)).execution_options(populate_existing=True))).scalars().first()
    if exam is None:
        taught = select(ClassSchedule.id).where(*key.matches(ClassSchedule), ClassSchedule.is_active.isnot(False)).limit(1)
        if (await db.execute(taught)).first() is None:
            raise _error("class_not_found", "This class isn't in that term's timetable", 404)
        exam = Exam(**key._asdict(), status=DRAFT, created_by=actor.id)
    elif _started(exam.exam_date, exam.start_time):
        raise _error("exam_over", "This exam has already started, so it can't be changed.")
    await _check_time(db, key, term, day, start, end)
    moved = (exam.exam_date, exam.start_time, exam.end_time) != (day, start, end)
    exam.audit_name = label = await _label(db, exam)
    if moved:
        exam.exam_date, exam.start_time, exam.end_time = day, start, end
    db.add(exam)
    await db.flush()

    bookings = {b.room_id: b for b in (await db.execute(
        select(ExamRoomBooking).where(ExamRoomBooking.exam_id == exam.id))).scalars()}
    await _check_rooms(db, exam, rooms, bookings)
    wanted = {r.room_id: r.invigilator_id for r in rooms}
    names = dict((await db.execute(select(ExamRoom.id, ExamRoom.name).where(ExamRoom.id.in_({*wanted, *bookings})))).all())
    for room_id in {*wanted, *bookings}:
        booking = bookings.get(room_id)
        if booking is None:
            booking = ExamRoomBooking(exam_id=exam.id, room_id=room_id, invigilator_id=wanted[room_id])
            booking.audit_name = f"{names[room_id]} for {label}"
            db.add(booking)
            continue
        booking.audit_name = f"{names[room_id]} for {label}"
        if room_id not in wanted:
            await db.delete(booking)
        elif booking.invigilator_id != wanted[room_id]:
            booking.invigilator_id = wanted[room_id]
    await db.flush()
    await _seat(db, exam, term)
    if moved and exam.status == PUBLISHED:
        await _tell(db, [exam], actor, "Exam moved", f"{label}: the exam is now on {_when(day, start, end)}.")
    return exam


async def remove(db, exam_id: int, actor: User) -> None:
    exam, _ = await _open(db, exam_id)
    if _started(exam.exam_date, exam.start_time):
        raise _error("exam_over", "This exam has already started, so it can't be removed.")
    exam.audit_name = label = await _label(db, exam)
    if exam.status == PUBLISHED:
        when = _when(exam.exam_date, exam.start_time, exam.end_time)
        await _tell(db, [exam], actor, "Exam cancelled", f"{label}: the exam on {when} was cancelled.")
    await db.delete(exam)
    await db.flush()


async def publish(db, term_id: int, *, faculty_id: Optional[int], semester: Optional[int], actor: User) -> int:
    """Show the drafts of a term (or of one faculty or semester) to students and teachers."""
    await _lock_term(db, term_id)
    where = [Exam.term_id == term_id, Exam.status == DRAFT]
    if faculty_id is not None:
        where.append(Exam.faculty_id == faculty_id)
    if semester is not None:
        where.append(Exam.semester == semester)
    exams = (await db.execute(select(Exam).where(*where).execution_options(populate_existing=True))).scalars().all()
    if not exams:
        raise _error("nothing_to_publish", "There are no draft exams to publish.")
    subjects = dict((await db.execute(select(Subject.id, Subject.name).join(Exam, Exam.subject_id == Subject.id).where(*where))).all())
    faculties = dict((await db.execute(select(Faculty.id, Faculty.name).join(Exam, Exam.faculty_id == Faculty.id).where(*where))).all())
    for exam in exams:
        exam.audit_name = f"{subjects[exam.subject_id]}, {faculties[exam.faculty_id]} semester {exam.semester}"
        exam.status = PUBLISHED
    await db.flush()
    await _tell(db, exams, actor, "Exam timetable published", "Your exam dates, rooms and seats are on the Exams page.")
    return len(exams)


async def _tell(db, exams: Sequence[Exam], actor: User, title: str, message: str) -> None:
    """One notification per class, and one for each student retaking a subject with it."""
    common = dict(title=title, message=message, type=NotificationType.info, priority=NotificationPriority.high,
                  sender_id=actor.id, sender_name=actor.full_name or actor.email, action_url="/student/exams", is_active=True)
    for faculty_id, semester in sorted({(e.faculty_id, e.semester) for e in exams}):
        db.add(EnhancedNotification(**common, scope=NotificationScope.faculty_specific, target_faculty_id=faculty_id,
                                    target_semester=semester))
    k = SubjectRetake
    retaking = await db.execute(
        select(Student.user_id).join(k, k.student_id == Student.id)
        .join(Exam, and_(*[getattr(Exam, f) == getattr(k, f) for f in ClassKey._fields]))
        .where(in_ids(Exam.id, [e.id for e in exams])).distinct())
    for user_id in retaking.scalars():
        db.add(EnhancedNotification(**common, scope=NotificationScope.individual, target_user_id=user_id))
    await db.flush()


async def list_classes(db, *, term_id: Optional[int], faculty_id: Optional[int], semester: Optional[int],
                       status: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    """Classes of a term (default: the timetable in use) with their exam, if it is scheduled."""
    terms = list(reversed(await load_terms(db)))
    if term_id is None:
        term = await get_timetable_term(db)
        term_id = term.id if term else None
    c, e = ClassSchedule, Exam
    scope = [c.term_id == term_id, or_(c.is_active.isnot(False), e.id.isnot(None))]
    if faculty_id is not None:
        scope.append(c.faculty_id == faculty_id)
    if semester is not None:
        scope.append(c.semester == semester)
    rooms = (select(func.array_agg(ExamRoom.name)).join(ExamRoomBooking, ExamRoomBooking.room_id == ExamRoom.id)
             .where(ExamRoomBooking.exam_id == e.id).correlate(e).scalar_subquery())
    base = (
        select(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.name.label("faculty_name"),
               Subject.name.label("subject_name"), Subject.code.label("subject_code"), e.id.label("exam_id"),
               e.exam_date, e.start_time, e.end_time, func.coalesce(e.status, NOT_SCHEDULED).label("status"),
               rooms.label("rooms"))
        .join(Faculty, Faculty.id == c.faculty_id).join(Subject, Subject.id == c.subject_id)
        .outerjoin(e, and_(*[getattr(e, f) == getattr(c, f) for f in ClassKey._fields]))
        .where(*scope).group_by(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.id, Subject.id, e.id)
    )
    classes = base.subquery()
    counts = dict((await db.execute(select(classes.c.status, func.count()).group_by(classes.c.status))).all())
    if status is not None:
        base = base.where(func.coalesce(e.status, NOT_SCHEDULED) == status)
    rows = (await db.execute(
        base.order_by(e.exam_date.asc().nulls_last(), e.start_time, Faculty.name, c.semester, Subject.name, c.subject_id, c.faculty_id)
        .offset(skip).limit(limit))).mappings().all()
    return {
        "term_id": term_id,
        "terms": [{"id": t.id, "name": t.name, "exam_start": t.exam_week_start, "exam_end": t.exam_week_end} for t in terms],
        "counts": {s: counts.get(s, 0) for s in (NOT_SCHEDULED, DRAFT, PUBLISHED)},
        "total": sum(counts.values()) if status is None else counts.get(status, 0),
        "classes": [{**r, "rooms": sorted(r["rooms"] or [])} for r in rows],
    }


# ------------------------------------------------------------------ who may sit


def _verdict(decision: Optional[ExamDecision], retake: bool, attendance: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Whether a student may sit: an administrator's decision, else the attendance in the subject.
    Retakes don't need attendance, and a subject without any recorded class can't bar anyone."""
    eligible = attendance.get("eligible") if attendance and not retake else None
    if decision is not None:
        allowed, basis = decision.allowed, "decision"
    elif retake:
        allowed, basis = True, "retake"
    elif eligible is None:
        allowed, basis = True, "no_attendance"
    else:
        allowed, basis = eligible, "attendance"
    return {"allowed": allowed, "basis": basis, "reason": decision.reason if decision else None,
            "percentage": attendance.get("percentage") if attendance and not retake else None}


async def _clashes(db, exam: Exam, roster: Sequence[tuple]) -> dict[int, str]:
    """Students who sit another exam at the same time. Only a retake can cause that."""
    k, own = SubjectRetake, aliased(SubjectRetake)
    same_time = [Exam.id != exam.id, *_at_the_same_time(exam.exam_date, exam.start_time, exam.end_time)]
    this_class = Student.id.in_(select(own.student_id).where(*_key(exam).matches(own)))
    elsewhere = await db.execute(
        select(k.student_id, Subject.name).join(Exam, and_(*[getattr(Exam, f) == getattr(k, f) for f in ClassKey._fields]))
        .join(Subject, Subject.id == Exam.subject_id).where(*same_time))
    own_class = await db.execute(
        select(Student.id, Subject.name)
        .join(Exam, and_(Exam.faculty_id == Student.faculty_id, Exam.semester == Student.semester))
        .join(Subject, Subject.id == Exam.subject_id)
        .where(*same_time, this_class, Student.graduated_on.is_(None)))
    here = {r[0] for r in roster}
    return {sid: name for sid, name in [*elsewhere.all(), *own_class.all()] if sid in here}


async def exam_view(db, exam_id: int, viewer: Viewer) -> dict[str, Any]:
    """An exam with its rooms and students. An invigilator sees the students of their own room and
    whether they may sit, not why."""
    exam = await db.get(Exam, exam_id)
    if exam is None:
        raise not_found("exam")
    b = ExamRoomBooking
    rooms = [dict(r) for r in (await db.execute(
        select(b.room_id, ExamRoom.name, ExamRoom.capacity, b.invigilator_id, Teacher.name.label("invigilator_name"))
        .join(ExamRoom, ExamRoom.id == b.room_id).outerjoin(Teacher, Teacher.id == b.invigilator_id)
        .where(b.exam_id == exam_id).order_by(ExamRoom.name))).mappings()]
    full = viewer.is_admin
    if not full:
        teaches = select(ClassSchedule.id).where(*_key(exam).matches(ClassSchedule), ClassSchedule.is_active.isnot(False),
                                                 ClassSchedule.teacher_id == viewer.teacher_id).limit(1)
        full = viewer.teacher_id is not None and (await db.execute(teaches)).first() is not None
        watches = viewer.teacher_id is not None and any(r["invigilator_id"] == viewer.teacher_id for r in rooms)
        if exam.status != PUBLISHED or not (full or watches):
            raise not_found("exam")
        if not full:
            rooms = [r for r in rooms if r["invigilator_id"] == viewer.teacher_id]
    term = await db.get(SemesterConfiguration, exam.term_id)
    subject, faculty = await db.get(Subject, exam.subject_id), await db.get(Faculty, exam.faculty_id)
    roster = await _roster(db, exam, term)
    seats = {s.student_id: s for s in (await db.execute(select(ExamSeat).where(ExamSeat.exam_id == exam_id))).scalars()}
    decisions = {d.student_id: d for d in (await db.execute(
        select(ExamDecision).where(ExamDecision.exam_id == exam_id))).scalars()}
    if not full:
        shown = {r["room_id"] for r in rooms}
        roster = [r for r in roster if r[0] in seats and seats[r[0]].room_id in shown]
    attendance = {}
    if roster:
        attendance = (await compute_students_by_subject(
            db, [r[0] for r in roster], subject_id=exam.subject_id, term_id=exam.term_id))["students"]
    clashes = await _clashes(db, exam, roster) if full else {}
    room_names, students = {r["room_id"]: r["name"] for r in rooms}, []
    for sid, number, name, retake in roster:
        seat = seats.get(sid)
        verdict = _verdict(decisions.get(sid), retake,
                           next((a for a in attendance.get(sid, ()) if a["subject_id"] == exam.subject_id), None))
        if not full:
            verdict.update(basis=None, reason=None, percentage=None)
        students.append({"student_id": sid, "student_number": number, "name": name, "retake": retake,
                         "room_id": seat.room_id if seat else None, "room": room_names.get(seat.room_id) if seat else None,
                         "seat_no": seat.seat_no if seat else None, "clash": clashes.get(sid), **verdict})
    return {
        "id": exam.id, **_key(exam)._asdict(), "term_name": term.semester_name, "faculty_name": faculty.name,
        "subject_name": subject.name, "subject_code": subject.code, "exam_date": exam.exam_date,
        "start_time": exam.start_time, "end_time": exam.end_time, "status": exam.status, "rooms": rooms,
        "term_started": term.start_date <= app_today(),
        "can_edit": viewer.manages and not _started(exam.exam_date, exam.start_time), "can_decide": viewer.manages,
        "minimum_percentage": (await get_attendance_policy(db)).minimum_percentage, "students": students,
    }


async def decide(db, exam_id: int, student_id: int, *, allowed: Optional[bool], reason: Optional[str], actor: User) -> None:
    """Let a student sit, or not, whatever their attendance. ``allowed=None`` goes back to the rule."""
    exam, term = await _open(db, exam_id)
    who = next((r for r in await _roster(db, exam, term) if r[0] == student_id), None)
    decision = (await db.execute(select(ExamDecision).where(
        ExamDecision.exam_id == exam_id, ExamDecision.student_id == student_id))).scalars().first()
    if who is None and decision is None:
        raise not_found("student")
    if allowed is None:
        if decision is None:
            return
    elif not reason:
        raise _error("reason_required", "Give a reason.", 400)
    student = await db.get(Student, student_id)
    user = await db.get(User, student.user_id)
    name = f"{user.full_name} ({student.student_id}) in {await _label(db, exam)}"
    if allowed is None:
        decision.audit_name = name
        await db.delete(decision)
    else:
        decision = decision or ExamDecision(exam_id=exam_id, student_id=student_id)
        decision.audit_name = name
        decision.allowed, decision.reason, decision.decided_by, decision.decided_at = allowed, reason, actor.id, app_now()
        db.add(decision)
    await db.flush()


# ------------------------------------------------------------------ students and teachers


async def _published(db, *where: Any) -> list:
    """Published exams of the current term (the last one between terms), or still to come."""
    term, today = await get_reporting_term(db), app_today()
    return (await db.execute(
        select(Exam, Subject.name, Subject.code, Faculty.name, SemesterConfiguration.semester_name)
        .join(Subject, Subject.id == Exam.subject_id).join(Faculty, Faculty.id == Exam.faculty_id)
        .join(SemesterConfiguration, SemesterConfiguration.id == Exam.term_id)
        .where(Exam.status == PUBLISHED, SemesterConfiguration.start_date <= today,
               or_(Exam.term_id == (term.id if term else None), Exam.exam_date >= today), *where)
        .order_by(Exam.exam_date, Exam.start_time, Exam.id))).all()


def _summary(exam: Exam, subject: str, code: str, faculty: str, term: str) -> dict[str, Any]:
    return {"id": exam.id, "subject_name": subject, "subject_code": code, "faculty_name": faculty, "semester": exam.semester,
            "term_name": term, "exam_date": exam.exam_date, "start_time": exam.start_time, "end_time": exam.end_time}


async def exams_of_student(db, student: Student) -> dict[str, Any]:
    """The student's published exams with their seat and whether they may sit."""
    today = app_today()
    retakes = {tuple(getattr(r, f) for f in ClassKey._fields) for r in (await db.execute(
        select(SubjectRetake).where(SubjectRetake.student_id == student.id))).scalars()}
    stays = (await load_stays(db, [student], Student.id == student.id, start=date.min, end=today))[student.id]
    classes = {(s.faculty_id, s.semester) for s in stays} | {(k[1], k[2]) for k in retakes}
    mine = []
    if classes:
        for row in await _published(db, or_(*[and_(Exam.faculty_id == f, Exam.semester == s) for f, s in classes])):
            exam = row[0]
            in_class = any((s.faculty_id, s.semester) == (exam.faculty_id, exam.semester)
                           and s.covers(min(exam.exam_date, today)) for s in stays)
            if in_class or _key(exam) in retakes:
                mine.append((row, not in_class))
    ids = [row[0].id for row, _ in mine]
    seats = {s.exam_id: (s, room) for s, room in (await db.execute(
        select(ExamSeat, ExamRoom.name).join(ExamRoom, ExamRoom.id == ExamSeat.room_id)
        .where(ExamSeat.student_id == student.id, ExamSeat.exam_id.in_(ids)))).all()}
    decisions = {d.exam_id: d for d in (await db.execute(
        select(ExamDecision).where(ExamDecision.student_id == student.id, ExamDecision.exam_id.in_(ids)))).scalars()}
    attendance: dict[int, dict[int, dict]] = defaultdict(dict)
    for term_id in {row[0].term_id for row, _ in mine}:
        found = await compute_students_by_subject(db, [student.id], term_id=term_id)
        attendance[term_id] = {a["subject_id"]: a for a in found["students"].get(student.id, [])}
    faculty = await db.get(Faculty, student.faculty_id) if student.faculty_id else None
    user = await db.get(User, student.user_id)
    return {
        "student": {"name": user.full_name, "student_number": student.student_id,
                    "faculty_name": faculty.name if faculty else None, "semester": student.semester},
        "minimum_percentage": (await get_attendance_policy(db)).minimum_percentage,
        "exams": [{
            **_summary(*row), "retake": retake,
            "room": seats[row[0].id][1] if row[0].id in seats else None,
            "seat_no": seats[row[0].id][0].seat_no if row[0].id in seats else None,
            **_verdict(decisions.get(row[0].id), retake, attendance[row[0].term_id].get(row[0].subject_id)),
        } for row, retake in mine],
    }


async def exams_of_teacher(db, teacher_id: int) -> list[dict[str, Any]]:
    """Published exams of the classes they teach, and those they watch over (with the room)."""
    c, b = aliased(ClassSchedule), ExamRoomBooking
    teaches = select(c.id).where(*[getattr(c, f) == getattr(Exam, f) for f in ClassKey._fields],
                                 c.teacher_id == teacher_id, c.is_active.isnot(False)).correlate(Exam).exists()
    watches = select(b.id).where(b.exam_id == Exam.id, b.invigilator_id == teacher_id).correlate(Exam).exists()
    rows = await _published(db, or_(teaches, watches))
    rooms: dict[int, str] = dict((await db.execute(
        select(b.exam_id, ExamRoom.name).join(ExamRoom, ExamRoom.id == b.room_id)
        .where(b.invigilator_id == teacher_id))).all())
    taught = set((await db.execute(select(Exam.id).where(teaches))).scalars())
    return [{**_summary(*row), "teaches": row[0].id in taught, "watches_room": rooms.get(row[0].id)} for row in rows]


__all__ = ["RoomChoice", "decide", "delete_room", "exam_view", "exams_of_student", "exams_of_teacher", "fill_seats",
           "list_classes", "list_rooms", "publish", "remove", "save", "save_room"]
