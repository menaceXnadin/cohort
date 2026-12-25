"""Staff records, contracts, leave of staff, salaries and payslips (DOMAIN_RULES §18).

Everything an admin sees or does here needs ``manage_hr``; teachers and admins see their own record
and payslips.
"""
from datetime import date
from decimal import Decimal
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_admin_or_teacher, require_permission
from app.core import permissions
from app.core.database import get_db
from app.models import User
from app.services import hr, leave_balance, payroll
from app.services.domain_errors import DomainError
from app.services.hr import ContractValues, StaffValues
from app.services.leave_balance import LeaveAllowance

router = APIRouter(prefix="/hr", tags=["hr"])

manage_hr = require_permission(permissions.MANAGE_HR)


def _words(longest: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=longest)]


def _maybe(longest: int):
    return Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=longest)]]


class StaffBody(BaseModel):
    number: _words(32)
    full_name: _maybe(255) = None
    phone: _maybe(20) = None
    home_address: _maybe(300) = None
    emergency_contact: _maybe(300) = None
    pan_number: _maybe(20) = None
    bank_name: _maybe(100) = None
    bank_account: _maybe(40) = None

    def values(self) -> StaffValues:
        return StaffValues(self.number, *(getattr(self, f) or None for f in StaffValues._fields[1:]))


class NewStaffBody(StaffBody):
    user_id: Optional[int] = None


class PhotoBody(BaseModel):
    photo: str = Field(max_length=3_000_000)  # base64, or a data: URL


class AccountBody(BaseModel):
    user_id: int


Money = Annotated[Decimal, Field(ge=-10_000_000, le=10_000_000, decimal_places=2)]


class PayItem(BaseModel):
    label: _words(100)
    amount: Money

    @field_validator("amount")
    @classmethod
    def not_zero(cls, value: Decimal) -> Decimal:
        if not value:
            raise ValueError("The amount can't be 0")
        return value


class ContractBody(BaseModel):
    kind: Literal["permanent", "fixed_term", "part_time"]
    job_title: _words(100)
    department: _maybe(100) = None
    starts_on: date
    ends_on: Optional[date] = None
    basic_salary: Decimal = Field(ge=0, le=10_000_000, decimal_places=2)
    pay_items: List[PayItem] = Field(default_factory=list, max_length=20)
    note: _maybe(1000) = None

    def values(self) -> ContractValues:
        return ContractValues(self.kind, self.job_title, self.department or None, self.starts_on, self.ends_on, self.basic_salary,
                              [{"label": i.label, "amount": float(i.amount)} for i in self.pay_items], self.note or None)


class LeaveBody(BaseModel):
    leave_type: Literal["sick", "family", "official", "other"]
    start_date: date
    end_date: date
    reason: _words(1000)


class ReasonBody(BaseModel):
    reason: _words(500)


class MonthBody(BaseModel):
    month: date


class ExtraBody(PayItem):
    staff_id: int


class FinishBody(BaseModel):
    net: Decimal


class PaidBody(BaseModel):
    paid_on: Optional[date]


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


def _search(text: Optional[str]) -> Optional[str]:
    return (text or "").strip() or None


# ---------------------------------------------------------------------------- own


@router.get("/me")
async def my_employment(user: User = Depends(require_admin_or_teacher), db: AsyncSession = Depends(get_db)):
    return {"record": await hr.view_own(db, user)}


@router.get("/me/payslips/{payslip_id}")
async def my_payslip(payslip_id: int, user: User = Depends(require_admin_or_teacher), db: AsyncSession = Depends(get_db)):
    return await _read(payroll.view_payslip(db, payslip_id, only_user=user.id))


# ---------------------------------------------------------------------------- staff


@router.get("/staff")
async def list_staff(show: Optional[Literal["working", "ending", "starting", "left", "no_contract"]] = None,
                     search: Optional[str] = Query(None, max_length=100), skip: int = Query(0, ge=0),
                     limit: int = Query(50, ge=1, le=200), _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return await hr.list_staff(db, show=show, search=_search(search), skip=skip, limit=limit)


@router.get("/accounts")
async def find_accounts(search: str = Query(min_length=1, max_length=100), _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    """Up to 10 teachers and admins who have no staff record."""
    return {"accounts": await hr.find_accounts(db, search.strip())}


@router.post("/staff")
async def add_staff(body: NewStaffBody, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return {"id": (await _commit(db, hr.add_staff(db, body.values(), user_id=body.user_id, full_name=body.full_name or None))).id}


@router.post("/staff/teachers")
async def add_teachers(_: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    """A record for every teacher who has none."""
    return {"added": await _commit(db, hr.add_teachers(db))}


@router.get("/staff/{staff_id}")
async def view_staff(staff_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return await _read(hr.view_staff(db, staff_id))


@router.put("/staff/{staff_id}")
async def change_staff(staff_id: int, body: StaffBody, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, hr.change_staff(db, staff_id, body.values(), body.full_name or None))
    return {"id": staff_id}


@router.delete("/staff/{staff_id}")
async def delete_staff(staff_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, hr.delete_staff(db, staff_id))
    return {"message": "Staff record deleted"}


@router.put("/staff/{staff_id}/photo")
async def set_photo(staff_id: int, body: PhotoBody, admin: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return {"photo_at": await _commit(db, hr.set_photo(db, staff_id, body.photo, admin))}


@router.get("/staff/{staff_id}/photo")
async def get_photo(staff_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return Response(await _read(hr.photo_of(db, staff_id)), media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/staff/{staff_id}/account")
async def link_account(staff_id: int, body: AccountBody, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, hr.link_account(db, staff_id, body.user_id))
    return {"id": staff_id}


@router.post("/staff/{staff_id}/contracts")
async def add_contract(staff_id: int, body: ContractBody, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return {"id": (await _commit(db, hr.add_contract(db, staff_id, body.values()))).id}


@router.put("/contracts/{contract_id}")
async def change_contract(contract_id: int, body: ContractBody, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, hr.change_contract(db, contract_id, body.values()))
    return {"id": contract_id}


@router.delete("/contracts/{contract_id}")
async def delete_contract(contract_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, hr.delete_contract(db, contract_id))
    return {"message": "Contract deleted"}


# ---------------------------------------------------------------------------- leave


@router.post("/staff/{staff_id}/leave")
async def record_leave(staff_id: int, body: LeaveBody, admin: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    """Approved leave without a request, also for people without an account."""
    made = await _commit(db, hr.record_leave(db, staff_id, leave_type=body.leave_type, start=body.start_date, end=body.end_date,
                                             reason=body.reason, actor=admin))
    return {"id": made.id}


@router.post("/staff/{staff_id}/leave/{leave_id}/cancel")
async def cancel_leave(staff_id: int, leave_id: int, body: ReasonBody, admin: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, hr.cancel_leave(db, staff_id, leave_id, reason=body.reason, actor=admin))
    return {"id": leave_id}


@router.get("/leave-allowance")
async def get_allowance(_: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return await leave_balance.get_allowance(db)


@router.put("/leave-allowance")
async def save_allowance(allowance: LeaveAllowance, admin: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, leave_balance.save_allowance(db, allowance, admin))
    return allowance


# ---------------------------------------------------------------------------- salaries


@router.get("/salaries")
async def list_months(skip: int = Query(0, ge=0), limit: int = Query(24, ge=1, le=100), _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return await payroll.list_months(db, skip=skip, limit=limit)


@router.post("/salaries")
async def start_month(body: MonthBody, admin: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return {"id": (await _commit(db, payroll.start_month(db, body.month, admin))).id}


@router.get("/salaries/{run_id}")
async def view_month(run_id: int, search: Optional[str] = Query(None, max_length=100), skip: int = Query(0, ge=0),
                     limit: int = Query(50, ge=1, le=200), _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    """A draft is calculated now; a finished month is read from its payslips."""
    return await _read(payroll.view_month(db, run_id, search=_search(search), skip=skip, limit=limit))


@router.delete("/salaries/{run_id}")
async def delete_draft(run_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, payroll.delete_draft(db, run_id))
    return {"message": "Draft deleted"}


@router.post("/salaries/{run_id}/extras")
async def add_extra(run_id: int, body: ExtraBody, admin: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return {"id": (await _commit(db, payroll.add_extra(db, run_id, body.staff_id, body.label, body.amount, admin))).id}


@router.delete("/extras/{extra_id}")
async def remove_extra(extra_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, payroll.remove_extra(db, extra_id))
    return {"message": "Taken off"}


@router.post("/salaries/{run_id}/finish")
async def finish(run_id: int, body: FinishBody, admin: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    """``net`` is the total that was on the screen."""
    return {"payslips": await _commit(db, payroll.finish(db, run_id, body.net, admin))}


@router.post("/salaries/{run_id}/reopen")
async def reopen(run_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, payroll.reopen(db, run_id))
    return {"id": run_id}


@router.put("/salaries/{run_id}/paid")
async def set_paid(run_id: int, body: PaidBody, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    await _commit(db, payroll.set_paid(db, run_id, body.paid_on))
    return {"id": run_id}


@router.get("/salaries/{run_id}/transfers")
async def transfers(run_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    """Bank accounts and amounts of a finished month."""
    return {"transfers": await _read(payroll.transfers(db, run_id))}


@router.get("/payslips/{payslip_id}")
async def view_payslip(payslip_id: int, _: User = Depends(manage_hr), db: AsyncSession = Depends(get_db)):
    return await _read(payroll.view_payslip(db, payslip_id, only_user=None))
