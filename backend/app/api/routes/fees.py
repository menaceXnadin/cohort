"""Fees: what classes pay, students' accounts and payments (DOMAIN_RULES §13).

Everything an admin sees or does here needs ``manage_fees``; a student sees their own account.
"""
from datetime import date
from decimal import Decimal
from typing import Annotated, List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_student, require_permission
from app.core import permissions
from app.core.clock import app_today
from app.core.database import get_db
from app.models import Student, User
from app.services import fees
from app.services.domain_errors import DomainError
from app.services.fees import FeeTerms

router = APIRouter(prefix="/fees", tags=["fees"])

manage_fees = require_permission(permissions.MANAGE_FEES)
Amount = Annotated[Decimal, Field(gt=0, le=100_000_000, decimal_places=2)]
Method = Literal["cash", "bank", "online", "cheque", "other"]
Semester = Annotated[int, Field(ge=1, le=8)]


def _words(longest: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=longest)]


class FeeBody(BaseModel):
    name: _words(100)
    amount: Amount
    due_on: date

    def terms(self) -> FeeTerms:
        return FeeTerms(self.name, self.amount, self.due_on)


class NewFeeBody(FeeBody):
    term_id: int
    faculty_ids: List[int] = Field(min_length=1, max_length=200)
    semesters: List[Semester] = Field(min_length=1, max_length=8)


class ReasonBody(BaseModel):
    reason: _words(300)


class ChargeBody(BaseModel):
    kind: Literal["charge", "discount"]
    description: _words(200)
    amount: Amount
    due_on: Optional[date] = None
    allow_credit: bool = False


class PaymentBody(BaseModel):
    amount: Amount
    method: Method
    reference: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]] = None
    paid_on: date
    request_id: UUID
    allow_credit: bool = False


async def _commit(db: AsyncSession, change):
    """Run a change and commit it; a refused one leaves nothing behind."""
    try:
        result = await change
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


async def _read(result):
    try:
        return await result
    except DomainError as err:
        raise err.to_http_exception()


@router.get("")
async def list_fees(term_id: Optional[int] = None, faculty_id: Optional[int] = None,
                    semester: Optional[int] = Query(None, ge=1, le=8), skip: int = Query(0, ge=0),
                    limit: int = Query(50, ge=1, le=100), _: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """Fees of a term's classes with how many students are charged, and how many still aren't."""
    return await fees.list_fees(db, term_id=term_id, faculty_id=faculty_id, semester=semester, skip=skip, limit=limit)


@router.post("")
async def add_fees(body: NewFeeBody, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """One fee for each chosen class. Nobody owes it until the class is charged."""
    return {"added": await _commit(db, fees.add_fees(db, admin, term_id=body.term_id, faculty_ids=body.faculty_ids,
                                                     semesters=body.semesters, fee=body.terms()))}


@router.get("/me")
async def my_fees(student: Student = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    return await fees.account(db, student.id, for_student=True)


@router.get("/me/payments/{payment_id}")
async def my_receipt(payment_id: int, student: Student = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    return await _read(fees.receipt(db, payment_id, student_id=student.id))


@router.get("/students")
async def list_students(status: Optional[Literal["owing", "overdue", "credit"]] = None, faculty_id: Optional[int] = None,
                        semester: Optional[int] = Query(None, ge=1, le=8), search: Optional[str] = Query(None, max_length=100),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                        _: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """Who owes what; the totals are for everyone the filters match."""
    return await fees.list_students(db, status=status, faculty_id=faculty_id, semester=semester,
                                    search=(search or "").strip() or None, skip=skip, limit=limit)


@router.get("/students/{student_id}")
async def get_account(student_id: int, _: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    return await _read(fees.account(db, student_id))


@router.post("/students/{student_id}/charges")
async def add_charge(student_id: int, body: ChargeBody, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """Charge one student, or give a discount."""
    made = await _commit(db, fees.add_charge(
        db, student_id, admin, description=body.description, amount=body.amount if body.kind == "charge" else -body.amount,
        due_on=body.due_on, allow_credit=body.allow_credit))
    return {"id": made.id}


@router.post("/charges/{charge_id}/cancel")
async def cancel_charge(charge_id: int, body: ReasonBody, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    await _commit(db, fees.cancel_charge(db, charge_id, admin, body.reason))
    return {"message": "Cancelled"}


@router.post("/students/{student_id}/payments")
async def record_payment(student_id: int, body: PaymentBody, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """Record money the office received. ``request_id`` makes sending it twice safe."""
    made = await _commit(db, fees.pay(db, student_id, admin, amount=body.amount, method=body.method,
                                      reference=body.reference or None, paid_on=body.paid_on, request_id=body.request_id,
                                      allow_credit=body.allow_credit))
    return {"id": made.id, "receipt_no": made.receipt_no}


@router.get("/payments")
async def list_payments(start: Optional[date] = Query(None, alias="from"), end: Optional[date] = Query(None, alias="to"),
                        method: Optional[Method] = None, search: Optional[str] = Query(None, max_length=100),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                        _: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """Payments received between two days (default: today) with their totals."""
    return await fees.list_payments(db, start=start or end or app_today(), end=end or app_today(), method=method,
                                    search=(search or "").strip() or None, skip=skip, limit=limit)


@router.get("/payments/{payment_id}")
async def get_receipt(payment_id: int, _: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    return await _read(fees.receipt(db, payment_id))


@router.post("/payments/{payment_id}/cancel")
async def cancel_payment(payment_id: int, body: ReasonBody, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    await _commit(db, fees.cancel_payment(db, payment_id, admin, body.reason))
    return {"message": "Cancelled"}


@router.put("/{fee_id}")
async def change_fee(fee_id: int, body: FeeBody, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    await _commit(db, fees.change_fee(db, fee_id, admin, body.terms()))
    return {"id": fee_id}


@router.delete("/{fee_id}")
async def delete_fee(fee_id: int, _: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    await _commit(db, fees.delete_fee(db, fee_id))
    return {"message": "Fee deleted"}


@router.post("/{fee_id}/charge")
async def charge_class(fee_id: int, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """Charge everyone in the class who isn't charged yet."""
    return {"charged": await _commit(db, fees.charge_class(db, fee_id, admin))}


@router.post("/{fee_id}/undo")
async def undo_charges(fee_id: int, body: ReasonBody, admin: User = Depends(manage_fees), db: AsyncSession = Depends(get_db)):
    """Take the fee off every account again."""
    return {"cancelled": await _commit(db, fees.undo_charges(db, fee_id, admin, body.reason))}
