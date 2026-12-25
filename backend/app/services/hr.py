"""Staff (DOMAIN_RULES §18): the only writer of ``staff`` and ``staff_contracts``.

A staff record belongs to a teacher's or admin's account, or to somebody without one. What they work as
and earn is in contracts, one after the other; salaries are in ``app.services.payroll``. Functions
flush; the caller commits.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple, Optional, Sequence

from sqlalchemy import and_, func, or_, select, update

from app.core.clock import app_now, app_today
from app.core.sql_utils import in_ids
from app.models import Admin, LeaveRequest, PayExtra, PayRun, Payslip, Staff, StaffContract, StaffPhoto, Teacher, User, UserRole
from app.services import leave, leave_balance
from app.services.domain_errors import conflict, invalid, not_found
from app.services.student_photos import to_jpeg

SOON = timedelta(days=60)
LEAVE_SHOWN = 50
PAYSLIPS_SHOWN = 60


class StaffValues(NamedTuple):
    """What the office fills in; the names are the columns."""
    number: str
    phone: Optional[str]
    home_address: Optional[str]
    emergency_contact: Optional[str]
    pan_number: Optional[str]
    bank_name: Optional[str]
    bank_account: Optional[str]


class ContractValues(NamedTuple):
    kind: str
    job_title: str
    department: Optional[str]
    starts_on: date
    ends_on: Optional[date]
    basic_salary: Decimal
    pay_items: list[dict[str, Any]]
    note: Optional[str]


#: What a contract can't change any more once somebody was paid by it.
PAID_FIELDS = ("kind", "starts_on", "basic_salary", "pay_items")

_C = StaffContract
name_of = func.coalesce(User.full_name, Staff.full_name)


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def month_end(month: date) -> date:
    return (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def _running(on: date):
    return and_(_C.starts_on <= on, or_(_C.ends_on.is_(None), _C.ends_on >= on))


# ---------------------------------------------------------------------------- people


async def _find(db, staff_id: int) -> tuple[Staff, str]:
    """The record, locked, with the person's name."""
    row = (await db.execute(select(Staff, name_of).outerjoin(User, User.id == Staff.user_id).where(Staff.id == staff_id)
                            .with_for_update(of=Staff).execution_options(populate_existing=True))).first()
    if row is None:
        raise not_found("staff")
    row[0].audit_name = f"{row[1]} ({row[0].number})"
    return row[0], row[1]


async def _refuse_number(db, number: str, besides: int = 0) -> None:
    if (await db.execute(select(Staff.id).where(func.lower(Staff.number) == number.lower(), Staff.id != besides))).first():
        raise conflict("number_exists", f"Somebody else already has the staff number {number}")


async def _account(db, user_id: int) -> User:
    """A teacher's or admin's account that has no staff record yet."""
    user = (await db.execute(select(User).where(User.id == user_id, User.role.in_([UserRole.faculty, UserRole.admin]))
                             .with_for_update(key_share=True))).scalars().first()
    if user is None:
        raise not_found("account")
    if (await db.execute(select(Staff.id).where(Staff.user_id == user_id))).first():
        raise conflict("account_used", f"{user.full_name} already has a staff record")
    return user


async def add_staff(db, values: StaffValues, *, user_id: Optional[int], full_name: Optional[str]) -> Staff:
    if (user_id is None) == (full_name is None):
        raise invalid("name_or_account", "Choose an account or type a name")
    name = (await _account(db, user_id)).full_name if user_id else full_name
    await _refuse_number(db, values.number)
    staff = Staff(user_id=user_id, full_name=full_name, **values._asdict())
    staff.audit_name = f"{name} ({values.number})"
    db.add(staff)
    await db.flush()
    return staff


async def add_teachers(db) -> int:
    """A record for every active teacher who has none, with their teacher ID as staff number."""
    rows = (await db.execute(select(Teacher.user_id, Teacher.teacher_id, Teacher.phone_number, User.full_name)
                             .join(User, User.id == Teacher.user_id)
                             .where(User.is_active.isnot(False), ~select(Staff.id).where(Staff.user_id == Teacher.user_id).exists())
                             .order_by(Teacher.id))).all()
    taken = set((await db.execute(select(func.lower(Staff.number)).join(Teacher, func.lower(Teacher.teacher_id) == func.lower(Staff.number)))).scalars())
    for user_id, number, phone, name in rows:
        if number.lower() in taken:
            raise conflict("number_exists", f"Somebody else already has the staff number {number}, the teacher ID of {name}")
        staff = Staff(user_id=user_id, number=number[:32], phone=phone[:20] if phone else None)
        staff.audit_name = f"{name} ({number})"
        db.add(staff)
    await db.flush()
    return len(rows)


async def set_photo(db, staff_id: int, data: str, actor: User) -> datetime:
    """Add or replace the photo for the ID card. Faces of staff aren't analysed."""
    image = await asyncio.to_thread(to_jpeg, data)
    staff, _ = await _find(db, staff_id)
    row = await db.get(StaffPhoto, staff_id)
    if row is None:
        row = StaffPhoto(staff_id=staff_id)
        db.add(row)
    row.image, row.uploaded_by, staff.photo_at = image, actor.id, app_now()
    await db.flush()
    return staff.photo_at


async def photo_of(db, staff_id: int) -> bytes:
    image = (await db.execute(select(StaffPhoto.image).where(StaffPhoto.staff_id == staff_id))).scalar()
    if image is None:
        raise not_found("photo")
    return image


async def change_staff(db, staff_id: int, values: StaffValues, full_name: Optional[str]) -> None:
    """The name of somebody with an account is changed on the account."""
    staff, _ = await _find(db, staff_id)
    await _refuse_number(db, values.number, staff_id)
    if staff.user_id is None:
        if not full_name:
            raise invalid("name_needed", "Type a name")
        staff.full_name = full_name
        staff.audit_name = f"{full_name} ({values.number})"
    for column, value in values._asdict().items():
        setattr(staff, column, value)
    await db.flush()


async def link_account(db, staff_id: int, user_id: int) -> None:
    """Somebody recorded by name got an account since."""
    staff, _ = await _find(db, staff_id)
    if staff.user_id:
        raise conflict("has_an_account", "This person already has an account")
    user = await _account(db, user_id)
    teacher_id = (await db.execute(select(Teacher.id).where(Teacher.user_id == user_id))).scalar()
    if teacher_id:
        mine = LeaveRequest.staff_id == staff_id
        if (await db.execute(select(LeaveRequest.id).where(LeaveRequest.teacher_id == teacher_id, LeaveRequest.status.in_(["pending", "approved"]))
                             .limit(1))).first() and (await db.execute(select(LeaveRequest.id).where(mine).limit(1))).first():
            raise conflict("both_have_leave", "Leave is recorded for both the person and the account. Cancel one side first")
        # A teacher's leave belongs to the teacher
        await db.execute(update(LeaveRequest).where(mine).values(staff_id=None, teacher_id=teacher_id).execution_options(synchronize_session=False))
    staff.user_id, staff.full_name = user_id, None
    staff.audit_name = f"{user.full_name} ({staff.number})"
    await db.flush()


async def delete_staff(db, staff_id: int) -> None:
    """Only a record made by mistake: who was paid or on leave stays on record."""
    staff, _ = await _find(db, staff_id)
    for model in (Payslip, PayExtra, LeaveRequest):
        if (await db.execute(select(model.id).where(model.staff_id == staff_id).limit(1))).first():
            raise conflict("staff_in_use", "This person has pay or leave on record. End the contract instead")
    for contract in (await db.execute(select(_C).where(_C.staff_id == staff_id))).scalars().all():
        contract.audit_name = staff.audit_name
        await db.delete(contract)
    await db.flush()
    await db.delete(staff)
    await db.flush()


async def find_accounts(db, search: str) -> list[dict[str, Any]]:
    """Up to 10 active teachers and admins without a staff record."""
    code = func.coalesce(Teacher.teacher_id, Admin.admin_id)
    rows = (await db.execute(
        select(User.id, User.full_name, User.role, code, Teacher.phone_number)
        .outerjoin(Teacher, Teacher.user_id == User.id).outerjoin(Admin, Admin.user_id == User.id)
        .where(User.role.in_([UserRole.faculty, UserRole.admin]), User.is_active.isnot(False),
               ~select(Staff.id).where(Staff.user_id == User.id).exists(),
               or_(User.full_name.icontains(search, autoescape=True), code.icontains(search, autoescape=True)))
        .order_by(func.lower(code) != search.lower(), User.full_name, User.id).limit(10))).all()
    return [{"user_id": i, "name": name, "is_teacher": role == UserRole.faculty, "number": number, "phone": phone}
            for i, name, role, number, phone in rows]


# ---------------------------------------------------------------------------- contracts


async def contracts_of(db, staff_ids: Sequence[int]) -> dict[int, list[StaffContract]]:
    found: dict[int, list[StaffContract]] = {i: [] for i in staff_ids}
    for contract in (await db.execute(select(_C).where(in_ids(_C.staff_id, staff_ids)).order_by(_C.starts_on))).scalars():
        found[contract.staff_id].append(contract)
    return found


def _check_dates(values: ContractValues) -> None:
    if values.kind == "fixed_term" and values.ends_on is None:
        raise invalid("end_needed", "A fixed-term contract needs a last day")
    if values.ends_on and values.ends_on < values.starts_on:
        raise invalid("invalid_dates", "The last day can't be before the first day")


def _refuse_overlap(values: ContractValues, others: Sequence[StaffContract]) -> None:
    for other in others:
        if other.starts_on <= (values.ends_on or date.max) and (other.ends_on or date.max) >= values.starts_on:
            raise conflict("overlaps", f"There is already a contract as {other.job_title} from {_day(other.starts_on)}"
                           + (f" to {_day(other.ends_on)}" if other.ends_on else ""))


async def add_contract(db, staff_id: int, values: ContractValues) -> StaffContract:
    """New terms from a day on. A contract that would still run then ends the day before."""
    staff, _ = await _find(db, staff_id)
    _check_dates(values)
    contracts = (await contracts_of(db, [staff_id]))[staff_id]
    for old in contracts:
        if old.starts_on < values.starts_on and (old.ends_on is None or old.ends_on >= values.starts_on):
            old.audit_name = staff.audit_name
            old.ends_on = values.starts_on - timedelta(days=1)
    _refuse_overlap(values, contracts)
    contract = StaffContract(staff_id=staff_id, **values._asdict())
    contract.audit_name = staff.audit_name
    db.add(contract)
    await db.flush()
    return contract


async def _find_contract(db, contract_id: int) -> tuple[StaffContract, Staff]:
    staff_id = (await db.execute(select(_C.staff_id).where(_C.id == contract_id))).scalar()
    if staff_id is None:
        raise not_found("contract")
    staff, _ = await _find(db, staff_id)  # locked first everywhere
    contract = (await db.execute(select(_C).where(_C.id == contract_id).execution_options(populate_existing=True))).scalars().first()
    if contract is None:
        raise not_found("contract")
    contract.audit_name = staff.audit_name
    return contract, staff


async def _paid_months(db, staff_id: int) -> list[date]:
    return list((await db.execute(select(PayRun.month).join(Payslip, Payslip.run_id == PayRun.id).where(Payslip.staff_id == staff_id))).scalars())


def _was_paid(contract: StaffContract, months: Sequence[date]) -> bool:
    return any(contract.starts_on <= month_end(m) and (contract.ends_on is None or contract.ends_on >= m) for m in months)


async def change_contract(db, contract_id: int, values: ContractValues) -> None:
    contract, staff = await _find_contract(db, contract_id)
    _check_dates(values)
    if _was_paid(contract, await _paid_months(db, staff.id)) and any(getattr(contract, f) != getattr(values, f) for f in PAID_FIELDS):
        raise conflict("was_paid", "Salaries were already finished with this contract. Add a new contract with the new terms instead")
    _refuse_overlap(values, [c for c in (await contracts_of(db, [staff.id]))[staff.id] if c.id != contract_id])
    for column, value in values._asdict().items():
        if getattr(contract, column) != value:
            setattr(contract, column, value)
    await db.flush()


async def delete_contract(db, contract_id: int) -> None:
    contract, staff = await _find_contract(db, contract_id)
    if _was_paid(contract, await _paid_months(db, staff.id)):
        raise conflict("was_paid", "Salaries were already finished with this contract, so it stays on record")
    await db.delete(contract)
    await db.flush()


# ---------------------------------------------------------------------------- leave


async def _person(db, staff: Staff) -> leave.Person:
    """Whose leave it is: a teacher's is kept with the teacher, also when they ask themselves."""
    user = await db.get(User, staff.user_id) if staff.user_id else None
    teacher_id = (await db.execute(select(Teacher.id).where(Teacher.user_id == staff.user_id))).scalar() if user else None
    return leave.Person(user, None, teacher_id, None if teacher_id else staff.id)


async def record_leave(db, staff_id: int, *, leave_type: str, start: date, end: date, reason: str, actor: User) -> LeaveRequest:
    staff, _ = await _find(db, staff_id)
    return await leave.record(db, await _person(db, staff), leave_type=leave_type, start=start, end=end, reason=reason, actor=actor)


async def cancel_leave(db, staff_id: int, leave_id: int, *, reason: str, actor: User) -> None:
    staff, _ = await _find(db, staff_id)
    if not (await db.execute(select(LeaveRequest.id).where(LeaveRequest.id == leave_id, (await _person(db, staff)).mine))).first():
        raise not_found("leave_request")
    await leave.cancel(db, leave_id, reason=reason, actor=actor)


# ---------------------------------------------------------------------------- reading


def _contract_view(c: StaffContract, paid: Sequence[date] = ()) -> dict[str, Any]:
    return {"id": c.id, "kind": c.kind, "job_title": c.job_title, "department": c.department, "starts_on": c.starts_on, "ends_on": c.ends_on,
            "basic_salary": float(c.basic_salary), "pay_items": c.pay_items, "note": c.note, "was_paid": _was_paid(c, paid)}


def state_of(contracts: Sequence[StaffContract], today: date) -> tuple[str, Optional[StaffContract]]:
    """``working | starting | left | no_contract`` and the contract that says so."""
    for c in contracts:
        if c.starts_on <= today and (c.ends_on is None or c.ends_on >= today):
            return "working", c
    if coming := [c for c in contracts if c.starts_on > today]:
        return "starting", coming[0]
    return ("left", contracts[-1]) if contracts else ("no_contract", None)


def has_contract_from(today: date):
    """Condition: works here today, or will."""
    return select(_C.id).where(_C.staff_id == Staff.id, or_(_C.ends_on.is_(None), _C.ends_on >= today)).exists()


def _with_states(show: str, today: date):
    """Condition for the list; the same meaning as ``state_of``."""
    def some(*where: Any):
        return select(_C.id).where(_C.staff_id == Staff.id, *where).exists()
    if show == "working":
        return some(_running(today))
    if show == "ending":  # soon, and nothing agreed for afterwards
        return and_(some(_running(today), _C.ends_on <= today + SOON), ~some(_C.starts_on > today))
    if show == "starting":
        return and_(~some(_running(today)), some(_C.starts_on > today))
    if show == "left":
        return and_(some(), ~some(or_(_C.ends_on.is_(None), _C.ends_on >= today)))
    return ~some()


async def list_staff(db, *, show: Optional[str], search: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    today = app_today()
    where = [_with_states(show, today)] if show else []
    if search:
        where.append(or_(name_of.icontains(search, autoescape=True), Staff.number.icontains(search, autoescape=True),
                         select(_C.id).where(_C.staff_id == Staff.id, or_(_C.job_title.icontains(search, autoescape=True),
                                                                         _C.department.icontains(search, autoescape=True))).exists()))
    base = select(Staff, name_of.label("name"), User.is_active, User.role).outerjoin(User, User.id == Staff.user_id).where(*where)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await db.execute(base.order_by(name_of, Staff.id).offset(skip).limit(limit))).all()
    contracts = await contracts_of(db, [r.Staff.id for r in rows])
    out = []
    for r in rows:
        state, c = state_of(contracts[r.Staff.id], today)
        out.append({"id": r.Staff.id, "number": r.Staff.number, "name": r.name, "account": _account_kind(r.role, r.is_active), "state": state,
                    "job_title": c.job_title if c else None, "department": c.department if c else None,
                    "starts_on": c.starts_on if c else None, "ends_on": c.ends_on if c else None})
    without = (await db.execute(select(func.count(Teacher.id)).join(User, User.id == Teacher.user_id).where(
        User.is_active.isnot(False), ~select(Staff.id).where(Staff.user_id == Teacher.user_id).exists()))).scalar_one()
    return {"total": total, "staff": out, "teachers_without_record": without}


def _account_kind(role: Any, is_active: Optional[bool]) -> Optional[str]:
    """``teacher | admin | deactivated``, None without an account."""
    if role is None:
        return None
    return "deactivated" if is_active is False else "teacher" if role == UserRole.faculty else "admin"


async def _record_view(db, staff: Staff, name: str) -> dict[str, Any]:
    contracts, paid = (await contracts_of(db, [staff.id]))[staff.id], await _paid_months(db, staff.id)
    state, current = state_of(contracts, app_today())
    person = await _person(db, staff)
    leaves = (await db.execute(select(LeaveRequest).where(person.mine).order_by(LeaveRequest.start_date.desc(), LeaveRequest.id.desc())
                               .limit(LEAVE_SHOWN))).scalars()
    slips = (await db.execute(select(Payslip.id, PayRun.month, Payslip.net, PayRun.paid_on).join(PayRun, PayRun.id == Payslip.run_id)
                              .where(Payslip.staff_id == staff.id).order_by(PayRun.month.desc()).limit(PAYSLIPS_SHOWN))).all()
    user = person.user
    return {
        "id": staff.id, "name": name, **{f: getattr(staff, f) for f in StaffValues._fields},
        "email": user.email if user else None, "account": _account_kind(user.role, user.is_active) if user else None, "state": state, "photo_at": staff.photo_at,
        "contract_id": current.id if current else None, "contracts": [_contract_view(c, paid) for c in reversed(contracts)],
        "leave_year": app_today().year, "balance": await leave_balance.balance(db, person.mine, app_today().year),
        # Without the reasons, which can be medical
        "leave": [{"id": x.id, "leave_type": x.leave_type, "start_date": x.start_date, "end_date": x.end_date,
                   "days": (x.end_date - x.start_date).days + 1, "status": x.status} for x in leaves],
        "payslips": [{"id": i, "month": month, "net": float(net), "paid_on": paid_on} for i, month, net, paid_on in slips],
    }


async def view_staff(db, staff_id: int) -> dict[str, Any]:
    row = (await db.execute(select(Staff, name_of).outerjoin(User, User.id == Staff.user_id).where(Staff.id == staff_id))).first()
    if row is None:
        raise not_found("staff")
    return await _record_view(db, row[0], row[1])


async def view_own(db, user: User) -> Optional[dict[str, Any]]:
    """What a teacher or admin sees of their own record: everything but the office's notes."""
    staff = (await db.execute(select(Staff).where(Staff.user_id == user.id))).scalars().first()
    if staff is None:
        return None
    view = await _record_view(db, staff, user.full_name)
    for contract in view["contracts"]:
        del contract["note"]
    return view
