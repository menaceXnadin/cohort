"""Hostels (DOMAIN_RULES §17): the only writer of the ``hostel*`` tables.

A stay is a student's bed in a room; it takes the bed from the moment it is given until the student
moves out. Fees are charged by month and hostel, onto the students' fee accounts through
``fees.charge_students``. Functions flush; the caller commits.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, NamedTuple, Optional, Sequence

from sqlalchemy import and_, func, insert, or_, select
from sqlalchemy.orm import aliased

from app.core.clock import app_today
from app.models import (
    EnhancedNotification, Faculty, FeeCharge, Hostel, HostelBill, HostelBillLine, HostelRoom, HostelStay,
    NotificationPriority, NotificationScope, NotificationType, Student, User,
)
from app.services import fees
from app.services.domain_errors import conflict, invalid, not_found

BILL_LOCK = 720_117  # pg advisory lock: a student who changed hostels is on one bill only
MAX_ROOMS = 500  # of one hostel
AHEAD = timedelta(days=365)
BILL_MONTHS_BACK = 12


class HostelValues(NamedTuple):
    """What the office fills in; the names are the columns."""
    name: str
    residents: str
    address: Optional[str]
    warden_name: Optional[str]
    warden_phone: Optional[str]


class RoomValues(NamedTuple):
    floor: Optional[str]
    beds: int
    monthly_fee: Optional[Decimal]


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def _money(amount: Optional[Decimal]) -> Optional[float]:
    return None if amount is None else float(amount)


_open = HostelStay.moved_out.is_(None)


# ---------------------------------------------------------------------------- hostels and rooms


async def _find_hostel(db, hostel_id: int) -> Hostel:
    hostel = (await db.execute(select(Hostel).where(Hostel.id == hostel_id).with_for_update()
                               .execution_options(populate_existing=True))).scalars().first()
    if hostel is None:
        raise not_found("hostel")
    return hostel


def _hostel_view(h: Hostel) -> dict[str, Any]:
    return {"id": h.id, "name": h.name, "residents": h.residents, "address": h.address,
            "warden_name": h.warden_name, "warden_phone": h.warden_phone}


async def list_hostels(db) -> list[dict[str, Any]]:
    """Every hostel with its beds. Beds of rooms out of use don't count."""
    used = HostelRoom.in_use
    rooms = (select(HostelRoom.hostel_id, func.count().filter(used).label("rooms"), func.sum(HostelRoom.beds).filter(used).label("beds"))
             .group_by(HostelRoom.hostel_id).subquery())
    stays = (select(HostelRoom.hostel_id, func.count().label("taken")).join(HostelStay, HostelStay.room_id == HostelRoom.id)
             .where(_open).group_by(HostelRoom.hostel_id).subquery())
    rows = (await db.execute(
        select(Hostel, func.coalesce(rooms.c.rooms, 0), func.coalesce(rooms.c.beds, 0), func.coalesce(stays.c.taken, 0))
        .outerjoin(rooms, rooms.c.hostel_id == Hostel.id).outerjoin(stays, stays.c.hostel_id == Hostel.id)
        .order_by(func.lower(Hostel.name)).limit(500))).all()
    return [{**_hostel_view(h), "rooms": n, "beds": beds, "taken": taken} for h, n, beds, taken in rows]


async def save_hostel(db, hostel_id: Optional[int], values: HostelValues) -> Hostel:
    hostel = Hostel() if hostel_id is None else await _find_hostel(db, hostel_id)
    if (await db.execute(select(Hostel.id).where(func.lower(Hostel.name) == values.name.lower(), Hostel.id != (hostel_id or 0)))).first():
        raise conflict("hostel_exists", f"There is already a hostel called {values.name}")
    for name, value in values._asdict().items():
        setattr(hostel, name, value)
    db.add(hostel)
    await db.flush()
    return hostel


async def delete_hostel(db, hostel_id: int) -> None:
    hostel = await _find_hostel(db, hostel_id)
    if (await db.execute(select(HostelRoom.id).where(HostelRoom.hostel_id == hostel_id).limit(1))).first():
        raise conflict("hostel_has_rooms", "This hostel has rooms. Delete them first")
    if (await db.execute(select(HostelBill.id).where(HostelBill.hostel_id == hostel_id).limit(1))).first():
        raise conflict("hostel_was_charged", "Fees were charged for this hostel, so it stays on record")
    await db.delete(hostel)
    await db.flush()


async def get_hostel(db, hostel_id: int) -> dict[str, Any]:
    """One hostel with its rooms and who lives in them."""
    hostel = (await db.execute(select(Hostel).where(Hostel.id == hostel_id))).scalars().first()
    if hostel is None:
        raise not_found("hostel")
    rooms = (await db.execute(select(HostelRoom).where(HostelRoom.hostel_id == hostel_id))).scalars().all()
    living: dict[int, list] = {r.id: [] for r in rooms}
    for room_id, student_id, name, moved_in in (await db.execute(
            select(HostelStay.room_id, Student.id, User.full_name, HostelStay.moved_in).join(HostelRoom, HostelRoom.id == HostelStay.room_id)
            .join(Student, Student.id == HostelStay.student_id).join(User, User.id == Student.user_id)
            .where(HostelRoom.hostel_id == hostel_id, _open).order_by(User.full_name, Student.id))).all():
        living[room_id].append({"student_id": student_id, "name": name, "moved_in": moved_in})
    # "9" before "10", and "A-2" after both
    rooms.sort(key=lambda r: (r.floor or "", not r.number.isdigit(), int(r.number) if r.number.isdecimal() else 0, r.number))
    return {**_hostel_view(hostel), "room_list": [
        {"id": r.id, "number": r.number, "floor": r.floor, "beds": r.beds, "monthly_fee": _money(r.monthly_fee),
         "in_use": r.in_use, "residents": living[r.id]} for r in rooms]}


async def _refuse_same_number(db, hostel_id: int, numbers: Sequence[str], besides: int = 0) -> None:
    same = (await db.execute(select(HostelRoom.number).where(
        HostelRoom.hostel_id == hostel_id, func.lower(HostelRoom.number).in_([n.lower() for n in numbers]), HostelRoom.id != besides)
        .limit(1))).scalar()
    if same:
        raise conflict("room_exists", f"This hostel already has a room {same}")


async def add_rooms(db, hostel_id: int, numbers: Sequence[str], values: RoomValues) -> int:
    """Alike rooms at once (at most 100, limited by the route)."""
    hostel = await _find_hostel(db, hostel_id)
    if len({n.lower() for n in numbers}) != len(numbers):
        raise invalid("number_twice", "A room number is in the list twice")
    await _refuse_same_number(db, hostel_id, numbers)
    have = (await db.execute(select(func.count(HostelRoom.id)).where(HostelRoom.hostel_id == hostel_id))).scalar_one()
    if have + len(numbers) > MAX_ROOMS:
        raise conflict("too_many_rooms", f"A hostel can have {MAX_ROOMS} rooms")
    for number in numbers:
        room = HostelRoom(hostel_id=hostel_id, number=number, in_use=True, **values._asdict())
        room.audit_name = f"{number} of {hostel.name}"
        db.add(room)
    await db.flush()
    return len(numbers)


async def _find_room(db, room_id: int) -> tuple[HostelRoom, Hostel]:
    row = (await db.execute(select(HostelRoom, Hostel).join(Hostel, Hostel.id == HostelRoom.hostel_id).where(HostelRoom.id == room_id)
                            .with_for_update(of=HostelRoom).execution_options(populate_existing=True))).first()
    if row is None:
        raise not_found("room")
    row[0].audit_name = f"{row[0].number} of {row[1].name}"
    return row[0], row[1]


async def _taken(db, room_id: int) -> int:
    return (await db.execute(select(func.count(HostelStay.id)).where(HostelStay.room_id == room_id, _open))).scalar_one()


async def change_room(db, room_id: int, number: str, in_use: bool, values: RoomValues) -> None:
    """A new fee counts from the next month that is charged."""
    room, _ = await _find_room(db, room_id)
    await _refuse_same_number(db, room.hostel_id, [number], room_id)
    taken = await _taken(db, room_id)
    if values.beds < taken:
        raise conflict("beds_taken", f"{taken} beds of this room are taken")
    if taken and not in_use:
        raise conflict("room_has_residents", "Somebody has a bed in this room. Move them first")
    room.number, room.in_use = number, in_use
    room.floor, room.beds, room.monthly_fee = values
    await db.flush()


async def delete_room(db, room_id: int) -> None:
    room, _ = await _find_room(db, room_id)
    if (await db.execute(select(HostelStay.id).where(HostelStay.room_id == room_id).limit(1))).first():
        raise conflict("room_was_used", "Somebody lived in this room, so it stays on record. Take it out of use instead")
    await db.delete(room)
    await db.flush()


# ---------------------------------------------------------------------------- students


_is_here = and_(func.coalesce(User.is_active, True), Student.graduated_on.is_(None))


def _named(search: str):
    return or_(User.full_name.icontains(search, autoescape=True), Student.student_id.icontains(search, autoescape=True))


async def find_students(db, search: str) -> list[dict[str, Any]]:
    """Up to 10 students by name or ID with the place they have; an exact ID first."""
    rows = (await db.execute(
        select(Student.id, Student.student_id, User.full_name, Student.semester, Faculty.name, Hostel.name, HostelRoom.number)
        .join(User, User.id == Student.user_id).outerjoin(Faculty, Faculty.id == Student.faculty_id)
        .outerjoin(HostelStay, and_(HostelStay.student_id == Student.id, _open)).outerjoin(HostelRoom, HostelRoom.id == HostelStay.room_id)
        .outerjoin(Hostel, Hostel.id == HostelRoom.hostel_id).where(_is_here, _named(search))
        .order_by((func.lower(Student.student_id) == search.lower()).desc(), User.full_name, Student.id).limit(10))).all()
    return [{"id": i, "student_number": number, "name": name, "semester": semester, "faculty_name": faculty,
             "place": f"{hostel}, room {room}" if room else None} for i, number, name, semester, faculty, hostel, room in rows]


async def _student(db, student_id: int) -> tuple[Student, User]:
    row = (await db.execute(select(Student, User).join(User, User.id == Student.user_id).where(Student.id == student_id)
                            .with_for_update(of=Student, key_share=True))).first()
    if row is None:
        raise not_found("student")
    return row[0], row[1]


async def _free_room(db, room_id: int) -> tuple[HostelRoom, Hostel]:
    room, hostel = await _find_room(db, room_id)
    if not room.in_use:
        raise conflict("room_not_in_use", f"Room {room.number} is out of use")
    if await _taken(db, room_id) >= room.beds:
        raise conflict("room_full", f"Every bed in room {room.number} is taken")
    return room, hostel


def _name_stay(stay: HostelStay, student: Student, user: User, room: HostelRoom, hostel: Hostel) -> None:
    stay.audit_name = f"{user.full_name} ({student.student_id}), {hostel.name} room {room.number}"


async def give_place(db, student_id: int, room_id: int, moved_in: date, actor: User) -> HostelStay:
    """``moved_in`` can be ahead; the bed is taken from now on either way."""
    student, user = await _student(db, student_id)
    today = app_today()
    if user.is_active is False or student.graduated_on:
        raise conflict("student_left", f"{user.full_name} has left the university")
    if abs(moved_in - today) > AHEAD:
        raise invalid("invalid_date", f"{_day(moved_in)} is more than a year away. Check the year")
    last_out = None
    for stay in (await db.execute(select(HostelStay).where(HostelStay.student_id == student_id))).scalars():
        if stay.moved_out is None:
            raise conflict("has_a_place", f"{user.full_name} already has a place. Move them to another room instead")
        last_out = max(last_out or stay.moved_out, stay.moved_out)
    if last_out and moved_in < last_out:
        raise invalid("overlaps", f"{user.full_name} lived in a hostel until {_day(last_out)}. Choose that day or a later one")
    room, hostel = await _free_room(db, room_id)
    stay = HostelStay(room_id=room_id, student_id=student_id, moved_in=moved_in, created_by=actor.id)
    _name_stay(stay, student, user, room, hostel)
    db.add(stay)
    await db.flush()
    await _tell(db, actor, user, "Your place in the hostel", f"{hostel.name}, room {room.number}, from {_day(moved_in)}.")
    return stay


async def _open_stay(db, stay_id: int) -> tuple[HostelStay, Student, User]:
    student_id = (await db.execute(select(HostelStay.student_id).where(HostelStay.id == stay_id))).scalar()
    if student_id is None:
        raise not_found("stay")
    student, user = await _student(db, student_id)  # locked first everywhere, then rooms
    stay = (await db.execute(select(HostelStay).where(HostelStay.id == stay_id)
                             .execution_options(populate_existing=True))).scalars().first()
    if stay is None or stay.moved_out:
        raise conflict("already_ended", f"{user.full_name} doesn't have this place any more")
    return stay, student, user


def _check_day(stay: HostelStay, on: date) -> None:
    if on > app_today():
        raise invalid("in_future", "This day is in the future. Record it on the day itself")
    if on < stay.moved_in:
        raise invalid("before_moving_in", f"The student moved in on {_day(stay.moved_in)}, after this day")


async def move(db, stay_id: int, room_id: int, on: date, actor: User) -> None:
    """To another room, also of another hostel. Before or on the day of moving in it only corrects the room."""
    stay, student, user = await _open_stay(db, stay_id)
    if stay.room_id == room_id:
        raise conflict("same_room", f"{user.full_name} already lives in this room")
    correcting = stay.moved_in > app_today() or on == stay.moved_in
    if not correcting:
        _check_day(stay, on)
    room, hostel = await _free_room(db, room_id)
    if correcting:
        _name_stay(stay, student, user, room, hostel)
        stay.room_id = room_id
        await db.flush()
    else:
        old_room, old_hostel = (await db.execute(select(HostelRoom, Hostel).join(Hostel, Hostel.id == HostelRoom.hostel_id)
                                                 .where(HostelRoom.id == stay.room_id))).one()
        _name_stay(stay, student, user, old_room, old_hostel)
        stay.moved_out, stay.ended_by = on, actor.id
        await db.flush()  # one open stay per student
        new = HostelStay(room_id=room_id, student_id=student.id, moved_in=on, created_by=actor.id)
        _name_stay(new, student, user, room, hostel)
        db.add(new)
        await db.flush()
    await _tell(db, actor, user, "New hostel room", f"You now have a place in {hostel.name}, room {room.number}.")


async def end(db, stay_id: int, on: date, actor: User) -> None:
    """The student moves out. A place that hasn't begun is deleted instead."""
    stay, student, user = await _open_stay(db, stay_id)
    room, hostel = (await db.execute(select(HostelRoom, Hostel).join(Hostel, Hostel.id == HostelRoom.hostel_id)
                                     .where(HostelRoom.id == stay.room_id))).one()
    _name_stay(stay, student, user, room, hostel)
    if stay.moved_in > app_today():
        await db.delete(stay)
        message = f"Your place in {hostel.name}, room {room.number} was cancelled."
    else:
        _check_day(stay, on)
        stay.moved_out, stay.ended_by = on, actor.id
        message = f"You moved out of {hostel.name}, room {room.number} on {_day(on)}."
    await db.flush()
    await _tell(db, actor, user, "Hostel place ended", message)


def _stay_view(stay: HostelStay, room: HostelRoom, hostel: Hostel) -> dict[str, Any]:
    return {"id": stay.id, "hostel_id": hostel.id, "hostel_name": hostel.name, "room_id": room.id, "room_number": room.number,
            "floor": room.floor, "monthly_fee": _money(room.monthly_fee), "moved_in": stay.moved_in, "moved_out": stay.moved_out,
            "has_begun": stay.moved_in <= app_today()}


async def list_stays(db, *, status: str, hostel_id: Optional[int], search: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    """``current`` (also those still to come) by name; ``past`` with the latest first."""
    where = [_open if status == "current" else ~_open]
    if hostel_id:
        where.append(HostelRoom.hostel_id == hostel_id)
    if search:
        where.append(or_(_named(search), func.lower(HostelRoom.number) == search.lower()))

    def of_people(*columns: Any):
        return (select(*columns).select_from(HostelStay).join(HostelRoom, HostelRoom.id == HostelStay.room_id)
                .join(Hostel, Hostel.id == HostelRoom.hostel_id).join(Student, Student.id == HostelStay.student_id)
                .join(User, User.id == Student.user_id).outerjoin(Faculty, Faculty.id == Student.faculty_id).where(*where))

    order = (User.full_name, HostelStay.id) if status == "current" else (HostelStay.moved_out.desc(), HostelStay.id.desc())
    total = (await db.execute(of_people(func.count(HostelStay.id)))).scalar_one()
    rows = (await db.execute(of_people(HostelStay, HostelRoom, Hostel, Student.id, Student.student_id, User.full_name, Student.semester,
                                       Faculty.name, _is_here).order_by(*order).offset(skip).limit(limit))).all()
    return {"total": total, "stays": [
        {**_stay_view(stay, room, hostel), "student": {"id": i, "student_number": number, "name": name, "semester": semester,
                                                       "faculty_name": faculty, "is_studying": here}}
        for stay, room, hostel, i, number, name, semester, faculty, here in rows]}


async def my_place(db, student: Student) -> dict[str, Any]:
    rows = (await db.execute(select(HostelStay, HostelRoom, Hostel).join(HostelRoom, HostelRoom.id == HostelStay.room_id)
                             .join(Hostel, Hostel.id == HostelRoom.hostel_id).where(HostelStay.student_id == student.id)
                             .order_by(HostelStay.moved_in.desc(), HostelStay.id.desc()))).all()
    now = next((row for row in rows if row[0].moved_out is None), None)
    return {"place": {**_stay_view(*now), "address": now[2].address, "warden_name": now[2].warden_name, "warden_phone": now[2].warden_phone} if now else None,
            "history": [_stay_view(*row) for row in rows if row[0].moved_out]}


# ---------------------------------------------------------------------------- monthly fees


def _month_end(month: date) -> date:
    return month.replace(day=monthrange(month.year, month.month)[1])


def _check_month(month: date) -> None:
    this = app_today().replace(day=1)
    away = (month.year - this.year) * 12 + month.month - this.month
    if month.day != 1 or not -BILL_MONTHS_BACK <= away <= 1:
        raise invalid("invalid_month", "Choose a month of the last year, this month or the next one")


def _to_charge(hostel_id: int, month: date):
    """Who lives here in the month and isn't charged for it yet, with their room's fee.

    Whoever changed rooms counts where they lived last. Moving out on the first day costs nothing."""
    last = (select(HostelStay.student_id, HostelStay.room_id)
            .where(HostelStay.moved_in <= _month_end(month), or_(_open, HostelStay.moved_out > month))
            .distinct(HostelStay.student_id).order_by(HostelStay.student_id, HostelStay.moved_in.desc(), HostelStay.id.desc()).subquery())
    return (select(last.c.student_id, HostelRoom.number, HostelRoom.monthly_fee).join(HostelRoom, HostelRoom.id == last.c.room_id)
            .where(HostelRoom.hostel_id == hostel_id, HostelRoom.monthly_fee.is_not(None),
                   ~select(HostelBillLine.id).where(HostelBillLine.student_id == last.c.student_id, HostelBillLine.month == month).exists()))


async def _bill(db, hostel_id: int, month: date) -> Optional[HostelBill]:
    return (await db.execute(select(HostelBill).where(HostelBill.hostel_id == hostel_id, HostelBill.month == month))).scalars().first()


async def preview_bill(db, hostel_id: int, month: date) -> dict[str, Any]:
    """What charging this month would do now."""
    _check_month(month)
    rows = _to_charge(hostel_id, month).subquery()
    students, amount = (await db.execute(select(func.count(), func.sum(rows.c.monthly_fee)).select_from(rows))).one()
    bill = await _bill(db, hostel_id, month)
    return {"students": students, "amount": float(amount or 0), "due_on": bill.due_on if bill else None}


async def charge_month(db, hostel_id: int, month: date, due_on: date, actor: User) -> int:
    """Charge the month's fee to everyone who isn't charged yet. Again later it only reaches newcomers."""
    _check_month(month)
    await db.execute(select(func.pg_advisory_xact_lock(BILL_LOCK)))
    hostel = await _find_hostel(db, hostel_id)
    if not month - timedelta(days=62) <= due_on <= max(month, app_today()) + timedelta(days=100):
        raise invalid("invalid_due_date", f"{_day(due_on)} is too far from {month:%B %Y}")
    rows = (await db.execute(_to_charge(hostel_id, month))).all()
    if not rows:
        raise conflict("nobody_to_charge", f"Nobody in {hostel.name} is left to charge for {month:%B %Y}")
    bill = await _bill(db, hostel_id, month)
    if bill is None:
        bill = HostelBill(hostel_id=hostel_id, month=month, due_on=due_on, created_by=actor.id)
        bill.audit_name = f"{hostel.name}, {month:%B %Y}"
        db.add(bill)
    else:
        bill.audit_name = f"{hostel.name}, {month:%B %Y}"
        bill.due_on = due_on  # of the latest charging; earlier charges keep theirs
    await db.flush()
    made = await fees.charge_students(db, actor, [(student_id, amount) for student_id, _, amount in rows], due_on=due_on,
                                      description=f"Hostel fee {month:%B %Y}, {hostel.name}")
    lines = [{"bill_id": bill.id, "student_id": student_id, "month": month, "charge_id": charge_id} for student_id, charge_id in made.items()]
    for i in range(0, len(lines), 1000):
        await db.execute(insert(HostelBillLine), lines[i:i + 1000])
    return len(lines)


async def undo_bill(db, bill_id: int, reason: str, actor: User) -> int:
    """Take a whole month back, for example when a fee was wrong. Money already paid stays as credit."""
    await db.execute(select(func.pg_advisory_xact_lock(BILL_LOCK)))
    row = (await db.execute(select(HostelBill, Hostel.name).join(Hostel, Hostel.id == HostelBill.hostel_id).where(HostelBill.id == bill_id))).first()
    if row is None:
        raise not_found("bill")
    bill, name = row
    charges = (await db.execute(select(HostelBillLine.charge_id).where(HostelBillLine.bill_id == bill_id))).scalars().all()
    cancelled = await fees.cancel_charges(db, actor, charges, reason, what=f"Hostel fee {bill.month:%B %Y}")
    bill.audit_name = f"{name}, {bill.month:%B %Y}"
    await db.delete(bill)  # its lines go with it
    await db.flush()
    return cancelled


async def list_bills(db, *, hostel_id: Optional[int], skip: int, limit: int) -> dict[str, Any]:
    """The latest month first. A charge the fees office cancelled no longer counts."""
    where = [HostelBill.hostel_id == hostel_id] if hostel_id else []
    total = (await db.execute(select(func.count(HostelBill.id)).where(*where))).scalar_one()
    line, charge = aliased(HostelBillLine), aliased(FeeCharge)
    rows = (await db.execute(
        select(HostelBill, Hostel.name, func.count(charge.id), func.coalesce(func.sum(charge.amount), 0))
        .join(Hostel, Hostel.id == HostelBill.hostel_id).outerjoin(line, line.bill_id == HostelBill.id)
        .outerjoin(charge, and_(charge.id == line.charge_id, charge.cancelled_at.is_(None))).where(*where)
        .group_by(HostelBill.id, Hostel.name).order_by(HostelBill.month.desc(), Hostel.name).offset(skip).limit(limit))).all()
    return {"total": total, "bills": [{"id": b.id, "hostel_id": b.hostel_id, "hostel_name": name, "month": b.month, "due_on": b.due_on,
                                       "students": n, "amount": float(amount)} for b, name, n, amount in rows]}


async def _tell(db, actor: User, user: User, title: str, message: str) -> None:
    db.add(EnhancedNotification(
        title=title, message=message, type=NotificationType.info, priority=NotificationPriority.medium, sender_id=actor.id,
        sender_name=actor.full_name or actor.email, action_url="/student/hostel", is_active=True,
        scope=NotificationScope.individual, target_user_id=user.id))
    await db.flush()
