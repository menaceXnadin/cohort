"""Fees (DOMAIN_RULES §13): the only writer of ``fees``, ``fee_charges`` and ``fee_payments``.

The office sets the fees of a class and then charges its students. Each student has one account:
charges, less discounts and payments. Payments aren't tied to a charge; they cover the oldest due
date first. Charges and payments are never deleted or rewritten, only cancelled with a reason.
This records money the office received; it doesn't take payments. Functions flush; the caller commits.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Iterable, NamedTuple, Optional, Sequence
from uuid import UUID

from sqlalchemy import Date, Integer, String, and_, case, cast, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from app.core.clock import app_now, app_today, to_app_tz
from app.core.sql_utils import in_ids
from app.models import (
    EnhancedNotification, Faculty, Fee, FeeCharge, FeePayment, NotificationPriority, NotificationScope, NotificationType,
    Student, User,
)
from app.services import audit_log
from app.services.class_sessions import roster_conditions
from app.services.domain_errors import DomainError, not_found
from app.services.term_service import Term, get_timetable_term, load_terms

ZERO = Decimal(0)
OWING, OVERDUE, CREDIT = "owing", "overdue", "credit"
# Around the term: early enough for an admission fee, and a mistyped year is refused
DUE_BEFORE, DUE_AFTER = timedelta(days=180), timedelta(days=365)
RECEIPT_LOCK = 720_113  # pg advisory lock: one payment at a time, so receipt numbers have no gaps


class FeeTerms(NamedTuple):
    name: str
    amount: Decimal
    due_on: date


def _error(code: str, message: str, http_status: int = 409, **details: Any) -> DomainError:
    return DomainError(code, message, http_status=http_status, details=details)


def _money(amount: Optional[Decimal]) -> float:
    return float(amount or 0)


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


# ---------------------------------------------------------------------------- fees of a class


async def _term(db, term_id: int) -> Term:
    term = next((t for t in await load_terms(db) if t.id == term_id), None)
    if term is None:
        raise not_found("term")
    return term


async def _find_fee(db, fee_id: int) -> Fee:
    fee = (await db.execute(select(Fee).where(Fee.id == fee_id).with_for_update()
                            .execution_options(populate_existing=True))).scalars().first()
    if fee is None:
        raise not_found("fee")
    fee.audit_name = f"{fee.name}, {await _faculty_name(db, fee.faculty_id)} semester {fee.semester}"
    return fee


async def _faculty_name(db, faculty_id: Optional[int]) -> Optional[str]:
    return (await db.execute(select(Faculty.name).where(Faculty.id == faculty_id))).scalar()


def _check_due(due_on: date, term: Term) -> None:
    if not term.start_date - DUE_BEFORE <= due_on <= term.end_date + DUE_AFTER:
        raise _error("invalid_due_date", f"{_day(due_on)} is too far from {term.name}. Check the year", 422)


async def _refuse_same_name(db, fee: FeeTerms, term_id: int, faculty_ids: Sequence[int], semesters: Sequence[int],
                            *, besides: Optional[int] = None) -> None:
    same = (await db.execute(
        select(Faculty.name, Fee.semester).join(Faculty, Faculty.id == Fee.faculty_id)
        .where(Fee.term_id == term_id, in_ids(Fee.faculty_id, faculty_ids), in_ids(Fee.semester, semesters),
               func.lower(Fee.name) == fee.name.lower(), Fee.id != (besides or 0))
        .order_by(Faculty.name, Fee.semester).limit(1))).first()
    if same:
        raise _error("fee_exists", f"{same[0]}, semester {same[1]} already has a fee called {fee.name}")


async def add_fees(db, actor: User, *, term_id: int, faculty_ids: Sequence[int], semesters: Sequence[int], fee: FeeTerms) -> int:
    """The same fee for every chosen faculty and semester; semesters a faculty doesn't have are left out."""
    term = await _term(db, term_id)
    _check_due(fee.due_on, term)
    faculties = (await db.execute(select(Faculty).where(in_ids(Faculty.id, faculty_ids)).order_by(Faculty.name))).scalars().all()
    if len(faculties) != len(set(faculty_ids)):
        raise not_found("faculty")
    await _refuse_same_name(db, fee, term_id, faculty_ids, semesters)
    made = []
    for faculty in faculties:
        for semester in sorted(set(semesters)):
            if semester <= (faculty.duration_semesters or 8):
                row = Fee(term_id=term_id, faculty_id=faculty.id, semester=semester, created_by=actor.id, **fee._asdict())
                row.audit_name = f"{fee.name}, {faculty.name} semester {semester}"
                made.append(row)
    if not made:
        raise _error("no_such_class", "These faculties don't have the chosen semesters", 422)
    db.add_all(made)
    await db.flush()
    return len(made)


async def _is_charged(db, fee_id: int) -> bool:
    return (await db.execute(select(FeeCharge.id).where(
        FeeCharge.fee_id == fee_id, FeeCharge.cancelled_at.is_(None)).limit(1))).first() is not None


async def change_fee(db, fee_id: int, actor: User, new: FeeTerms) -> None:
    """Name and amount only while nobody is charged. A new due date also counts for those who are."""
    fee = await _find_fee(db, fee_id)
    term = await _term(db, fee.term_id)
    charged = await _is_charged(db, fee_id)
    if charged and (new.name, new.amount) != (fee.name, fee.amount):
        raise _error("fee_charged", "Students are already charged, so only the due date can change. "
                     "Take the charges back first, or add another fee")
    moved = new.due_on != fee.due_on
    if moved:
        _check_due(new.due_on, term)
    await _refuse_same_name(db, new, fee.term_id, [fee.faculty_id], [fee.semester], besides=fee.id)
    fee.name, fee.amount, fee.due_on = new
    await db.flush()
    if charged and moved:
        told = (await db.execute(
            update(FeeCharge).where(FeeCharge.fee_id == fee_id, FeeCharge.cancelled_at.is_(None))
            .values(due_on=new.due_on).returning(FeeCharge.student_id)
            .execution_options(synchronize_session=False))).scalars().all()
        await _tell(db, actor, told, "New due date for a fee", f"{fee.name} is now due on {_day(new.due_on)}.")


async def delete_fee(db, fee_id: int) -> None:
    fee = await _find_fee(db, fee_id)
    if await _is_charged(db, fee_id):
        raise _error("fee_charged", "Students are charged with this fee. Take the charges back first")
    await db.delete(fee)
    await db.flush()


def _uncharged(fee_id: Any, term: Term, faculty_id: int, semester: int) -> list:
    """Active students in the class now (or on the term's last day) without a charge for this fee. Needs ``JOIN users``."""
    return [*roster_conditions(faculty_id, semester, min(term.end_date, app_today())),
            ~select(FeeCharge.id).where(FeeCharge.fee_id == fee_id, FeeCharge.student_id == Student.id,
                                        FeeCharge.cancelled_at.is_(None)).exists()]


async def charge_class(db, fee_id: int, actor: User) -> int:
    """Charge everyone in the class who isn't charged yet. Doing it again only reaches newcomers."""
    fee = await _find_fee(db, fee_id)
    term = await _term(db, fee.term_id)
    if app_today() < term.start_date:
        raise _error("term_not_started", f"{term.name} starts on {_day(term.start_date)}. "
                     "Its classes aren't known before then, so students can't be charged yet")
    students = select(
        Student.id, literal(fee.id, Integer), literal(fee.name, String), literal(fee.amount, Fee.amount.type),
        literal(fee.due_on, Date), literal(actor.id, Integer),
    ).join(User, User.id == Student.user_id).where(*_uncharged(fee.id, term, fee.faculty_id, fee.semester))
    charged = (await db.execute(
        insert(FeeCharge).from_select(["student_id", "fee_id", "description", "amount", "due_on", "created_by"], students)
        .returning(FeeCharge.student_id))).scalars().all()
    if charged:
        await audit_log.record(db, "charged", fee)
        await _tell(db, actor, charged, "New fee", f"{fee.name}: Rs. {fee.amount:,.2f}, due on {_day(fee.due_on)}.")
    return len(charged)


async def undo_charges(db, fee_id: int, actor: User, reason: str) -> int:
    """Take the fee off every account. Money already paid stays there as credit."""
    fee = await _find_fee(db, fee_id)
    told = (await db.execute(
        update(FeeCharge).where(FeeCharge.fee_id == fee_id, FeeCharge.cancelled_at.is_(None))
        .values(cancelled_at=app_now(), cancelled_by=actor.id, cancel_reason=reason).returning(FeeCharge.student_id)
        .execution_options(synchronize_session=False))).scalars().all()
    if not told:
        raise _error("not_charged", "Nobody is charged with this fee")
    await audit_log.record(db, "charges_undone", fee)
    await _tell(db, actor, told, "Fee taken back", f"You no longer owe {fee.name}. {reason}")
    return len(told)


async def list_fees(db, *, term_id: Optional[int], faculty_id: Optional[int], semester: Optional[int],
                    skip: int, limit: int) -> dict[str, Any]:
    terms = await load_terms(db)
    if term_id is None:
        current = await get_timetable_term(db) or (terms[-1] if terms else None)
        term_id = current.id if current else None
    term = next((t for t in terms if t.id == term_id), None)
    where = [Fee.term_id == term_id]
    if faculty_id:
        where.append(Fee.faculty_id == faculty_id)
    if semester:
        where.append(Fee.semester == semester)
    total = (await db.execute(select(func.count(Fee.id)).where(*where))).scalar_one()
    charged = select(func.count(FeeCharge.id)).where(
        FeeCharge.fee_id == Fee.id, FeeCharge.cancelled_at.is_(None)).correlate(Fee).scalar_subquery()
    rows = (await db.execute(select(Fee, Faculty.name, charged).join(Faculty, Faculty.id == Fee.faculty_id).where(*where)
                             .order_by(Faculty.name, Fee.semester, Fee.due_on, Fee.id).offset(skip).limit(limit))).all()
    started = term is not None and term.start_date <= app_today()
    waiting: dict[int, int] = {}
    if started:
        for faculty, sem in {(f.faculty_id, f.semester) for f, *_ in rows}:
            ids = [f.id for f, *_ in rows if (f.faculty_id, f.semester) == (faculty, sem)]
            waiting.update((await db.execute(
                select(Fee.id, func.count(Student.id)).select_from(Fee).join(Student, literal(True))
                .join(User, User.id == Student.user_id)
                .where(in_ids(Fee.id, ids), *_uncharged(Fee.id, term, faculty, sem)).group_by(Fee.id))).tuples().all())
    return {
        "term_id": term_id, "terms": [{"id": t.id, "name": t.name} for t in reversed(terms)], "total": total,
        "starts_on": None if started or term is None else term.start_date.isoformat(),
        "fees": [{"id": f.id, "faculty_id": f.faculty_id, "faculty_name": name, "semester": f.semester, "name": f.name,
                  "amount": _money(f.amount), "due_on": f.due_on.isoformat(), "charged": n,
                  "to_charge": waiting.get(f.id, 0) if started else None} for f, name, n in rows],
    }


# ---------------------------------------------------------------------------- one student's account


async def _student(db, student_id: int, *, lock: bool = False) -> tuple[Student, str]:
    stmt = select(Student, User.full_name).join(User, User.id == Student.user_id).where(Student.id == student_id)
    row = (await db.execute(stmt.with_for_update(of=Student, key_share=True) if lock else stmt)).first()
    if row is None:
        raise not_found("student")
    return row[0], row[1]


async def _balance(db, student_id: int) -> Decimal:
    owed = select(func.coalesce(func.sum(FeeCharge.amount), 0)).where(
        FeeCharge.student_id == student_id, FeeCharge.cancelled_at.is_(None)).scalar_subquery()
    paid = select(func.coalesce(func.sum(FeePayment.amount), 0)).where(
        FeePayment.student_id == student_id, FeePayment.cancelled_at.is_(None)).scalar_subquery()
    return (await db.execute(select(owed - paid))).scalar_one()


async def _refuse_too_much(db, student_id: int, amount: Decimal, allow_credit: bool) -> None:
    balance = max(await _balance(db, student_id), ZERO)
    if amount > balance and not allow_credit:
        raise _error("more_than_owed", f"The student owes Rs. {balance:,.2f}. The rest would stay as credit for later fees",
                     balance=_money(balance))


async def add_charge(db, student_id: int, actor: User, *, description: str, amount: Decimal, due_on: Optional[date],
                     allow_credit: bool = False) -> FeeCharge:
    """A charge for one student, or a discount (negative ``amount``, no due date)."""
    student, name = await _student(db, student_id, lock=True)
    if amount > 0 and due_on is None:
        raise _error("due_date_required", "Choose a due date", 422)
    if amount > 0 and abs((due_on - app_today()).days) > DUE_AFTER.days:
        raise _error("invalid_due_date", f"{_day(due_on)} is more than a year away. Check the year", 422)
    if amount < 0:
        await _refuse_too_much(db, student_id, -amount, allow_credit)
    charge = FeeCharge(student_id=student_id, description=description, amount=amount,
                       due_on=due_on if amount > 0 else None, created_by=actor.id)
    charge.audit_name = f"{description} for {name} ({student.student_id})"
    db.add(charge)
    await db.flush()
    if amount > 0:
        await _tell(db, actor, [student_id], "New fee", f"{description}: Rs. {amount:,.2f}, due on {_day(due_on)}.")
    else:
        await _tell(db, actor, [student_id], "Fee discount", f"{description}: Rs. {-amount:,.2f} off your fees.")
    return charge


async def charge_students(db, actor: User, amounts: Sequence[tuple[int, Decimal]], *, description: str, due_on: date) -> dict[int, int]:
    """The same charge for many students, each with their own amount → student: charge. The caller logs it."""
    made: dict[int, int] = {}
    for i in range(0, len(amounts), 1000):
        made.update((await db.execute(insert(FeeCharge).values([
            {"student_id": student_id, "description": description, "amount": amount, "due_on": due_on, "created_by": actor.id}
            for student_id, amount in amounts[i:i + 1000]]).returning(FeeCharge.student_id, FeeCharge.id))).tuples().all())
    await _tell(db, actor, list(made), "New fee", f"{description}, due on {_day(due_on)}. See the amount under My Fees.")
    return made


async def cancel_charges(db, actor: User, charge_ids: Sequence[int], reason: str, *, what: str) -> int:
    """Take back many charges at once, leaving out those already cancelled. The caller logs it."""
    told = (await db.execute(
        update(FeeCharge).where(in_ids(FeeCharge.id, charge_ids), FeeCharge.cancelled_at.is_(None))
        .values(cancelled_at=app_now(), cancelled_by=actor.id, cancel_reason=reason).returning(FeeCharge.student_id)
        .execution_options(synchronize_session=False))).scalars().all()
    await _tell(db, actor, told, "Fee taken back", f"You no longer owe {what}. {reason}")
    return len(told)


async def cancel_charge(db, charge_id: int, actor: User, reason: str) -> None:
    """Take back a charge or discount made for one student. A class fee is waived with a discount instead,
    or the next charging of the class would bring it back."""
    charge = (await db.execute(select(FeeCharge).where(FeeCharge.id == charge_id).with_for_update())).scalars().first()
    if charge is None:
        raise not_found("charge")
    if charge.cancelled_at:
        raise _error("already_cancelled", "This is already cancelled")
    if charge.fee_id:
        raise _error("class_fee", "This is a fee of the whole class. Give this student a discount instead")
    student, name = await _student(db, charge.student_id)
    charge.audit_name = f"{charge.description} for {name} ({student.student_id})"
    _cancel(charge, actor, reason)
    await db.flush()
    await _tell(db, actor, [charge.student_id], "Fee account corrected", f"{charge.description} was cancelled. {reason}")


def _cancel(row: FeeCharge | FeePayment, actor: User, reason: str) -> None:
    row.cancelled_at, row.cancelled_by, row.cancel_reason = app_now(), actor.id, reason


def _settle(charges: Iterable[FeeCharge], credit: Decimal) -> dict[int, Decimal]:
    """What is still open of each charge when ``credit`` covers the oldest due date first."""
    still_open = {}
    for c in sorted(charges, key=lambda c: (c.due_on, c.id)):
        covered = min(c.amount, credit)
        still_open[c.id], credit = c.amount - covered, credit - covered
    return still_open


async def unpaid(db, student_id: int) -> list[tuple[FeeCharge, Decimal]]:
    """The charges that aren't fully paid, oldest due date first, with what is still open of each."""
    charges = (await db.execute(select(FeeCharge).where(
        FeeCharge.student_id == student_id, FeeCharge.cancelled_at.is_(None)))).scalars().all()
    paid = (await db.execute(select(func.coalesce(func.sum(FeePayment.amount), ZERO)).where(
        FeePayment.student_id == student_id, FeePayment.cancelled_at.is_(None)))).scalar_one()
    owed = {c.id: c for c in charges if c.amount > 0}
    still_open = _settle(owed.values(), paid - sum((c.amount for c in charges if c.amount < 0), ZERO))
    return [(owed[i], amount) for i, amount in still_open.items() if amount]


async def account(db, student_id: int, *, for_student: bool = False) -> dict[str, Any]:
    student, name = await _student(db, student_id)
    who, by = aliased(User), aliased(User)

    async def load(model, actor_id, *order):
        return (await db.execute(
            select(model, who.full_name, by.full_name).outerjoin(who, who.id == actor_id)
            .outerjoin(by, by.id == model.cancelled_by).where(model.student_id == student_id).order_by(*order))).all()

    charges = await load(FeeCharge, FeeCharge.created_by, FeeCharge.created_at.desc(), FeeCharge.id.desc())
    payments = await load(FeePayment, FeePayment.received_by, FeePayment.receipt_no.desc())
    active = [c for c, *_ in charges if c.cancelled_at is None]
    fees, discounts = [c for c in active if c.amount > 0], [c for c in active if c.amount < 0]
    charged, discounted = sum((c.amount for c in fees), ZERO), -sum((c.amount for c in discounts), ZERO)
    paid = sum((p.amount for p, *_ in payments if p.cancelled_at is None), ZERO)
    still_open, today = _settle(fees, discounted + paid), app_today()
    ahead = sorted((c.due_on, still_open[c.id]) for c in fees if still_open[c.id] and c.due_on >= today)
    next_due = {"due_on": ahead[0][0].isoformat(), "amount": _money(sum(a for d, a in ahead if d == ahead[0][0]))} if ahead else None

    def staff(**names: Any) -> dict[str, Any]:
        return {} if for_student else names

    return {
        "today": today.isoformat(),
        "student": {"id": student.id, "student_number": student.student_id, "name": name, "semester": student.semester,
                    "faculty_name": await _faculty_name(db, student.faculty_id)},
        "charged": _money(charged), "discounts": _money(discounted), "paid": _money(paid),
        "balance": _money(charged - discounted - paid),
        "overdue": _money(sum((still_open[c.id] for c in fees if c.due_on < today), ZERO)), "next_due": next_due,
        "charges": [{
            "id": c.id, "description": c.description, "amount": _money(c.amount), "due_on": c.due_on and c.due_on.isoformat(),
            "open": _money(still_open.get(c.id)), "is_overdue": bool(still_open.get(c.id)) and c.due_on < today,
            "added_on": to_app_tz(c.created_at).date().isoformat(),
            **staff(added_by=added_by, can_cancel=c.fee_id is None and c.cancelled_at is None,
                    cancelled=c.cancelled_at is not None, cancel_reason=c.cancel_reason, cancelled_by=cancelled_by),
        } for c, added_by, cancelled_by in charges if not (for_student and c.cancelled_at)],
        "payments": [{**_payment_view(p), **staff(received_by=received_by, cancelled_by=cancelled_by)}
                     for p, received_by, cancelled_by in payments],
    }


# ---------------------------------------------------------------------------- payments


def _payment_view(p: FeePayment) -> dict[str, Any]:
    return {"id": p.id, "receipt_no": p.receipt_no, "amount": _money(p.amount), "method": p.method, "reference": p.reference,
            "paid_on": p.paid_on.isoformat(), "cancelled": p.cancelled_at is not None, "cancel_reason": p.cancel_reason}


async def pay(db, student_id: int, actor: User, *, amount: Decimal, method: str, reference: Optional[str], paid_on: date,
              request_id: UUID, allow_credit: bool = False) -> FeePayment:
    """Record money received. Sending the same form twice records it once."""
    if paid_on > app_today():
        raise _error("paid_in_future", "The payment date can't be in the future", 422)
    await db.execute(select(func.pg_advisory_xact_lock(RECEIPT_LOCK)))
    student, name = await _student(db, student_id, lock=True)
    same = (await db.execute(select(FeePayment).where(FeePayment.request_id == request_id))).scalars().first()
    if same:
        if (same.student_id, same.amount, same.method, same.paid_on, same.reference) == (student_id, amount, method, paid_on, reference):
            return same
        raise _error("already_recorded", f"This payment was already recorded as receipt {same.receipt_no}. "
                     "Close this window and look at the account")
    await _refuse_too_much(db, student_id, amount, allow_credit)
    number = (await db.execute(select(func.coalesce(func.max(FeePayment.receipt_no), 0) + 1))).scalar_one()
    payment = FeePayment(receipt_no=number, student_id=student_id, amount=amount, method=method, reference=reference,
                         paid_on=paid_on, request_id=request_id, received_by=actor.id)
    payment.audit_name = f"{number} of {name} ({student.student_id})"
    db.add(payment)
    await db.flush()
    await _tell(db, actor, [student_id], "Payment received", f"Rs. {amount:,.2f}, receipt {number}.")
    return payment


async def cancel_payment(db, payment_id: int, actor: User, reason: str) -> None:
    """For a mistake: the receipt keeps its number and says it is cancelled, and the student owes the amount again."""
    payment = (await db.execute(select(FeePayment).where(FeePayment.id == payment_id).with_for_update())).scalars().first()
    if payment is None:
        raise not_found("payment")
    if payment.cancelled_at:
        raise _error("already_cancelled", "This payment is already cancelled")
    student, name = await _student(db, payment.student_id)
    payment.audit_name = f"{payment.receipt_no} of {name} ({student.student_id})"
    _cancel(payment, actor, reason)
    await db.flush()
    await _tell(db, actor, [payment.student_id], "Payment cancelled",
                f"Receipt {payment.receipt_no} for Rs. {payment.amount:,.2f} was cancelled. {reason}")


async def receipt(db, payment_id: int, *, student_id: Optional[int] = None) -> dict[str, Any]:
    """One payment to print; with ``student_id`` only that student's own."""
    receiver = aliased(User)
    row = (await db.execute(
        select(FeePayment, Student, User.full_name, Faculty.name, receiver.full_name)
        .join(Student, Student.id == FeePayment.student_id).join(User, User.id == Student.user_id)
        .outerjoin(Faculty, Faculty.id == Student.faculty_id).outerjoin(receiver, receiver.id == FeePayment.received_by)
        .where(FeePayment.id == payment_id))).first()
    if row is None or student_id not in (None, row[0].student_id):
        raise not_found("payment")
    payment, student, name, faculty, received_by = row
    return {**_payment_view(payment), "received_by": received_by,
            "student": {"id": student.id, "student_number": student.student_id, "name": name, "semester": student.semester,
                        "faculty_name": faculty}}


def _named(search: Optional[str], *also: Any) -> list:
    return [or_(User.full_name.icontains(search, autoescape=True), Student.student_id.icontains(search, autoescape=True), *also)] if search else []


async def list_payments(db, *, start: date, end: date, method: Optional[str], search: Optional[str],
                        skip: int, limit: int) -> dict[str, Any]:
    """Payments by date, the newest receipt first, with the totals of all of them (cancelled ones don't count)."""
    where = [FeePayment.paid_on.between(start, end), *_named(search, cast(FeePayment.receipt_no, String) == search)]
    if method:
        where.append(FeePayment.method == method)

    def of_people(*columns):
        return (select(*columns).select_from(FeePayment).join(Student, Student.id == FeePayment.student_id)
                .join(User, User.id == Student.user_id).where(*where))

    sums = (await db.execute(of_people(FeePayment.method, func.count(), func.sum(FeePayment.amount).filter(FeePayment.cancelled_at.is_(None)))
                             .group_by(FeePayment.method).order_by(FeePayment.method))).all()
    rows = (await db.execute(of_people(FeePayment, Student.student_id, User.full_name)
                             .order_by(FeePayment.receipt_no.desc()).offset(skip).limit(limit))).all()
    return {"from": start.isoformat(), "to": end.isoformat(), "total": sum(n for _, n, _ in sums), "amount": _money(sum((a or ZERO for *_, a in sums), ZERO)),
            "by_method": [{"method": m, "amount": _money(a)} for m, _, a in sums if a],
            "payments": [{**_payment_view(p), "student_id": p.student_id, "student_number": number, "name": name}
                         for p, number, name in rows]}


# ---------------------------------------------------------------------------- who owes


async def list_students(db, *, status: Optional[str], faculty_id: Optional[int], semester: Optional[int],
                        search: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    """Students with a fee account, the largest debt first; also those who left or graduated.

    ``overdue`` is the same as in ``account``: what is due before today, less every discount and payment."""
    past = or_(FeeCharge.amount < 0, FeeCharge.due_on < app_today())
    c = (select(FeeCharge.student_id, func.sum(FeeCharge.amount).label("owed"),
                func.sum(case((past, FeeCharge.amount), else_=0)).label("past"))
         .where(FeeCharge.cancelled_at.is_(None)).group_by(FeeCharge.student_id).subquery())
    p = (select(FeePayment.student_id, func.sum(FeePayment.amount).label("paid"))
         .where(FeePayment.cancelled_at.is_(None)).group_by(FeePayment.student_id).subquery())
    paid = func.coalesce(p.c.paid, 0)
    balance, overdue = func.coalesce(c.c.owed, 0) - paid, func.greatest(func.coalesce(c.c.past, 0) - paid, 0)
    where = _named(search)
    if faculty_id:
        where.append(Student.faculty_id == faculty_id)
    if semester:
        where.append(Student.semester == semester)
    if status:
        where.append({OWING: balance > 0, OVERDUE: overdue > 0, CREDIT: balance < 0}[status])
    rows = (select(Student.id, Student.student_id.label("number"), User.full_name.label("name"), Student.semester,
                   Faculty.name.label("faculty"), and_(func.coalesce(User.is_active, True), Student.graduated_on.is_(None)).label("studying"),
                   balance.label("balance"), overdue.label("overdue"))
            .join(User, User.id == Student.user_id).outerjoin(Faculty, Faculty.id == Student.faculty_id)
            .outerjoin(c, c.c.student_id == Student.id).outerjoin(p, p.c.student_id == Student.id).where(*where)).subquery()
    total, owed, late = (await db.execute(select(
        func.count(), func.sum(func.greatest(rows.c.balance, 0)), func.sum(rows.c.overdue)).select_from(rows))).one()
    page = (await db.execute(select(rows).order_by(rows.c.overdue.desc(), rows.c.balance.desc(), rows.c.name, rows.c.id)
                             .offset(skip).limit(limit))).all()
    return {"total": total, "owed": _money(owed), "overdue": _money(late),
            "students": [{"id": s.id, "student_number": s.number, "name": s.name, "semester": s.semester, "faculty_name": s.faculty,
                          "is_studying": s.studying, "balance": _money(s.balance), "overdue": _money(s.overdue)} for s in page]}


# ---------------------------------------------------------------------------- telling students


async def _tell(db, actor: User, student_ids: Sequence[int], title: str, message: str) -> None:
    """Each student gets their own notice: fees are nobody else's business, and a class changes over time."""
    users = (await db.execute(select(Student.user_id).where(in_ids(Student.id, student_ids)))).scalars().all()
    db.add_all([EnhancedNotification(
        title=title, message=message[:1000], type=NotificationType.info, priority=NotificationPriority.medium, sender_id=actor.id,
        sender_name=actor.full_name or actor.email, action_url="/student/fees", is_active=True,
        scope=NotificationScope.individual, target_user_id=user_id) for user_id in users])
    await db.flush()
