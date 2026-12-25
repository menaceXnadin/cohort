"""Monthly salaries (DOMAIN_RULES §18): the only writer of ``pay_runs``, ``pay_extras`` and ``payslips``.

A month starts as a draft that is calculated from the contracts and the leave each time it is read, so it
is never out of date. Finishing it writes one payslip per person, which nothing changes afterwards.
Functions flush; the caller commits.
"""
from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

from sqlalchemy import delete, func, insert, or_, select

from app.core.clock import app_now, app_today
from app.core.sql_utils import in_ids
from app.models import (
    EnhancedNotification, NotificationPriority, NotificationScope, NotificationType, PayExtra, PayRun, Payslip, Staff,
    StaffContract, Teacher, User, UserRole,
)
from app.services import leave_balance
from app.services.domain_errors import conflict, invalid, not_found
from app.services.hr import month_end, name_of
from app.services.instructional_calendar import daterange

MONTHS_BACK = 12
CHUNK = 1000
ZERO = Decimal(0)


def _round(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), ROUND_HALF_UP)


def month_name(month: date) -> str:
    return f"{month:%B %Y}"


@dataclass
class Slip:
    """What one person gets in a month."""
    staff_id: int
    number: str
    name: str
    user_id: Optional[int]
    is_teacher: bool
    pan_number: Optional[str]
    bank_name: Optional[str]
    bank_account: Optional[str]
    job_title: Optional[str] = None
    department: Optional[str] = None
    lines: list[dict[str, Any]] = field(default_factory=list)  # {label, amount: Decimal, extra_id?}

    @property
    def gross(self) -> Decimal:
        return sum((x["amount"] for x in self.lines if x["amount"] > 0), ZERO)

    @property
    def deductions(self) -> Decimal:
        return -sum((x["amount"] for x in self.lines if x["amount"] < 0), ZERO)

    @property
    def net(self) -> Decimal:
        return self.gross - self.deductions


def contract_lines(contracts: list[StaffContract], month: date, unpaid: set[date], open_days: set[date]) -> list[dict[str, Any]]:
    """Pay of one month from the contracts that run in it.

    A contract that covers part of the month pays that share of its days. An unpaid day costs the basic
    salary divided by the working days of the month, so a whole month of unpaid leave pays no basic salary."""
    last, days = month_end(month), monthrange(month.year, month.month)[1]
    amounts: dict[str, Decimal] = {}
    basic = off = ZERO
    covered = unpaid_count = 0
    for c in contracts:
        start, end = max(c.starts_on, month), min(c.ends_on or last, last)
        share = (end - start).days + 1
        covered += share
        earned = c.basic_salary * share / days
        missed = sum(d in unpaid for d in daterange(start, end))
        unpaid_count += missed
        off += min(earned, c.basic_salary * missed / len(open_days)) if missed else ZERO
        basic += earned
        for item in c.pay_items:
            amounts[item["label"]] = amounts.get(item["label"], ZERO) + Decimal(str(item["amount"])) * share / days
    label = "Basic salary" if covered == days else f"Basic salary ({covered} of {days} days)"
    lines = [(label, basic), *amounts.items(), (f"Unpaid leave ({unpaid_count} {'day' if unpaid_count == 1 else 'days'})", -off)]
    return [{"label": text, "amount": rounded} for text, amount in lines if (rounded := _round(amount))]


async def _calculate(db, run: PayRun) -> list[Slip]:
    """The payslips the month would have now, by name."""
    month, last = run.month, month_end(run.month)
    contracts: dict[int, list[StaffContract]] = defaultdict(list)
    for c in (await db.execute(select(StaffContract).where(
            StaffContract.starts_on <= last, or_(StaffContract.ends_on.is_(None), StaffContract.ends_on >= month))
            .order_by(StaffContract.starts_on).execution_options(populate_existing=True))).scalars():
        contracts[c.staff_id].append(c)
    extras: dict[int, list[PayExtra]] = defaultdict(list)
    for x in (await db.execute(select(PayExtra).where(PayExtra.run_id == run.id).order_by(PayExtra.id))).scalars():
        extras[x.staff_id].append(x)
    unpaid, open_days = await leave_balance.unpaid_days(db, month, last), await leave_balance.working_days(db, month, last)
    slips = []
    for staff, name, role, teacher_id in (await db.execute(
            select(Staff, name_of, User.role, Teacher.id).outerjoin(User, User.id == Staff.user_id).outerjoin(Teacher, Teacher.user_id == Staff.user_id)
            .where(in_ids(Staff.id, {*contracts, *extras})).order_by(name_of, Staff.id).execution_options(populate_existing=True))).all():
        mine = contracts.get(staff.id, [])
        off = unpaid.get(("teacher", teacher_id) if teacher_id else ("staff", staff.id), set())
        slips.append(Slip(
            staff.id, staff.number, name, staff.user_id, role == UserRole.faculty, staff.pan_number, staff.bank_name, staff.bank_account,
            mine[-1].job_title if mine else None, mine[-1].department if mine else None,
            [*(contract_lines(mine, month, off, open_days) if mine else []),
             *({"label": x.label, "amount": x.pay_amount, "extra_id": x.id} for x in extras.get(staff.id, []))]))
    return slips


# ---------------------------------------------------------------------------- changing


async def _find(db, run_id: int) -> PayRun:
    run = (await db.execute(select(PayRun).where(PayRun.id == run_id).with_for_update().execution_options(populate_existing=True))).scalars().first()
    if run is None:
        raise not_found("pay_run")
    run.audit_name = month_name(run.month)
    return run


async def _draft(db, run_id: int) -> PayRun:
    run = await _find(db, run_id)
    if run.status != "draft":
        raise conflict("already_finished", f"The salaries of {month_name(run.month)} are finished. Open them again to change something")
    return run


async def start_month(db, month: date, actor: User) -> PayRun:
    today = app_today().replace(day=1)
    away = (month.year - today.year) * 12 + month.month - today.month
    if month.day != 1 or not -MONTHS_BACK <= away <= 0:
        raise invalid("invalid_month", "Choose this month or one of the last 12")
    await db.execute(select(func.pg_advisory_xact_lock(720_118)))  # two people starting the same month
    if (await db.execute(select(PayRun.id).where(PayRun.month == month))).first():
        raise conflict("month_exists", f"The salaries of {month_name(month)} were already started")
    run = PayRun(month=month, status="draft", created_by=actor.id)
    run.audit_name = month_name(month)
    db.add(run)
    await db.flush()
    return run


async def delete_draft(db, run_id: int) -> None:
    run = await _draft(db, run_id)
    if (await db.execute(select(PayExtra.id).where(PayExtra.run_id == run_id).limit(1))).first():
        raise conflict("has_extras", "One-off pay was added to this month. Take it off first")
    await db.delete(run)
    await db.flush()


async def _staff_name(db, staff_id: int) -> str:
    row = (await db.execute(select(name_of, Staff.number).select_from(Staff).outerjoin(User, User.id == Staff.user_id).where(Staff.id == staff_id))).first()
    if row is None:
        raise not_found("staff")
    return f"{row[0]} ({row[1]})"


async def add_extra(db, run_id: int, staff_id: int, label: str, amount: Decimal, actor: User) -> PayExtra:
    run = await _draft(db, run_id)
    name = await _staff_name(db, staff_id)
    if not (await db.execute(select(StaffContract.id).where(
            StaffContract.staff_id == staff_id, StaffContract.starts_on <= month_end(run.month),
            or_(StaffContract.ends_on.is_(None), StaffContract.ends_on >= run.month)).limit(1))).first():
        raise conflict("not_in_month", f"{name} has no contract in {month_name(run.month)}")
    extra = PayExtra(run_id=run_id, staff_id=staff_id, label=label, pay_amount=amount, created_by=actor.id)
    extra.audit_name = f"{name}, {month_name(run.month)}"
    db.add(extra)
    await db.flush()
    return extra


async def remove_extra(db, extra_id: int) -> None:
    run_id = (await db.execute(select(PayExtra.run_id).where(PayExtra.id == extra_id))).scalar()
    if run_id is None:
        raise not_found("pay_extra")
    run = await _draft(db, run_id)
    extra = (await db.execute(select(PayExtra).where(PayExtra.id == extra_id))).scalars().first()
    if extra is None:
        raise not_found("pay_extra")
    extra.audit_name = f"{await _staff_name(db, extra.staff_id)}, {month_name(run.month)}"
    await db.delete(extra)
    await db.flush()


async def finish(db, run_id: int, expected: Decimal, actor: User) -> int:
    """Write the payslips. ``expected`` is the total the office saw, so nothing changes unnoticed."""
    run = await _draft(db, run_id)
    slips = await _calculate(db, run)
    if not slips:
        raise conflict("nobody_to_pay", f"Nobody has a contract in {month_name(run.month)}")
    for s in slips:
        if s.net < 0:
            raise conflict("negative_pay", f"{s.name} would get less than nothing. Take off less this month")
    total = sum((s.net for s in slips), ZERO)
    if total != expected:
        raise conflict("total_changed", "A contract or leave changed since you opened this month. Check the new total and try again", total=float(total))
    rows = [{"run_id": run.id, "staff_id": s.staff_id, "number": s.number, "name": s.name, "job_title": s.job_title, "department": s.department,
             "pan_number": s.pan_number, "bank_name": s.bank_name, "bank_account": s.bank_account,
             "lines": [{"label": x["label"], "amount": float(x["amount"])} for x in s.lines],
             "gross": s.gross, "deductions": s.deductions, "net": s.net} for s in slips]
    for i in range(0, len(rows), CHUNK):
        await db.execute(insert(Payslip), rows[i:i + CHUNK])
    run.status, run.finished_by, run.finished_at = "final", actor.id, app_now()
    db.add_all([EnhancedNotification(
        title="New payslip", message=f"Your payslip for {month_name(run.month)} is ready.", type=NotificationType.info,
        priority=NotificationPriority.medium, sender_id=actor.id, sender_name=actor.full_name or actor.email, is_active=True,
        action_url="/teacher/employment" if s.is_teacher else "/app/employment", scope=NotificationScope.individual, target_user_id=s.user_id)
        for s in slips if s.user_id])
    await db.flush()
    return len(slips)


async def reopen(db, run_id: int) -> None:
    """Back to a draft, to correct something before the money is sent. The payslips are written again later."""
    run = await _find(db, run_id)
    if run.status != "final":
        raise conflict("not_finished", "These salaries aren't finished yet")
    if run.paid_on:
        raise conflict("already_paid", "These salaries are paid. Correct a mistake with one-off pay in the next month")
    await db.execute(delete(Payslip).where(Payslip.run_id == run_id))
    run.status, run.finished_by, run.finished_at = "draft", None, None
    await db.flush()


async def set_paid(db, run_id: int, on: Optional[date]) -> None:
    """The day the money was sent; None takes back a wrong entry."""
    run = await _find(db, run_id)
    if run.status != "final":
        raise conflict("not_finished", "Finish these salaries first")
    if on and not run.month <= on <= app_today():
        raise invalid("invalid_date", f"Choose a day from {run.month.day} {month_name(run.month)} to today")
    run.paid_on = on
    await db.flush()


# ---------------------------------------------------------------------------- reading


def _run_view(run: PayRun) -> dict[str, Any]:
    return {"id": run.id, "month": run.month, "status": run.status, "paid_on": run.paid_on}


async def list_months(db, *, skip: int, limit: int) -> dict[str, Any]:
    """The latest first. A draft has no numbers here: they are calculated when it is opened."""
    total = (await db.execute(select(func.count(PayRun.id)))).scalar_one()
    rows = (await db.execute(select(PayRun, func.count(Payslip.id), func.sum(Payslip.net)).outerjoin(Payslip, Payslip.run_id == PayRun.id)
                             .group_by(PayRun.id).order_by(PayRun.month.desc()).offset(skip).limit(limit))).all()
    return {"total": total, "runs": [{**_run_view(run), "people": n if run.status == "final" else None,
                                      "net": None if net is None else float(net)} for run, n, net in rows]}


async def _get(db, run_id: int) -> PayRun:
    run = (await db.execute(select(PayRun).where(PayRun.id == run_id))).scalars().first()
    if run is None:
        raise not_found("pay_run")
    return run


async def view_month(db, run_id: int, *, search: Optional[str], skip: int, limit: int) -> dict[str, Any]:
    run = await _get(db, run_id)
    if run.status == "draft":
        rows = [{"payslip_id": None, "staff_id": s.staff_id, "number": s.number, "name": s.name, "job_title": s.job_title,
                 "has_bank": bool(s.bank_account), "lines": [{**x, "amount": float(x["amount"])} for x in s.lines],
                 "gross": s.gross, "deductions": s.deductions, "net": s.net} for s in await _calculate(db, run)]
    else:
        rows = [{"payslip_id": p.id, "staff_id": p.staff_id, "number": p.number, "name": p.name, "job_title": p.job_title,
                 "has_bank": bool(p.bank_account), "lines": p.lines, "gross": p.gross, "deductions": p.deductions, "net": p.net}
                for p in (await db.execute(select(Payslip).where(Payslip.run_id == run_id).order_by(Payslip.name, Payslip.staff_id))).scalars()]
    totals = {k: float(sum((r[k] for r in rows), ZERO)) for k in ("gross", "deductions", "net")}
    everybody, without_bank = len(rows), sum(not r["has_bank"] for r in rows)
    if search:
        rows = [r for r in rows if search.lower() in f"{r['name']}\n{r['number']}\n{r['job_title'] or ''}".lower()]
    return {**_run_view(run), "people": everybody, "without_bank": without_bank, **totals, "total": len(rows),
            "payslips": [{**r, **{k: float(r[k]) for k in ("gross", "deductions", "net")}} for r in rows[skip:skip + limit]]}


async def transfers(db, run_id: int) -> list[dict[str, Any]]:
    """What the bank needs to pay a finished month."""
    if (await _get(db, run_id)).status != "final":
        raise conflict("not_finished", "Finish these salaries first")
    rows = (await db.execute(select(Payslip.number, Payslip.name, Payslip.bank_name, Payslip.bank_account, Payslip.net)
                             .where(Payslip.run_id == run_id).order_by(Payslip.name, Payslip.staff_id))).all()
    return [{"number": r.number, "name": r.name, "bank_name": r.bank_name, "bank_account": r.bank_account, "net": float(r.net)} for r in rows]


async def view_payslip(db, payslip_id: int, *, only_user: Optional[int]) -> dict[str, Any]:
    """One payslip; with ``only_user`` only that person's own."""
    where = [Payslip.id == payslip_id] + ([Staff.user_id == only_user] if only_user else [])
    row = (await db.execute(select(Payslip, PayRun).join(PayRun, PayRun.id == Payslip.run_id).join(Staff, Staff.id == Payslip.staff_id)
                            .where(*where))).first()
    if row is None:
        raise not_found("payslip")
    p, run = row
    return {"id": p.id, "run_id": run.id, "month": run.month, "paid_on": run.paid_on,
            **{f: getattr(p, f) for f in ("staff_id", "number", "name", "job_title", "department", "pan_number", "bank_name", "bank_account", "lines")},
            "gross": float(p.gross), "deductions": float(p.deductions), "net": float(p.net)}
