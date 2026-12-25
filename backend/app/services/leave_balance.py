"""How much leave the people who work here have (DOMAIN_RULES §18): allowances, days taken, unpaid days.

Counted from approved leave on demand, nothing is stored. A day of leave counts when the university is
open. In each calendar year and for each type, the first days are paid until the allowance is used up;
the days after that are unpaid.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Iterable, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.models import LeaveRequest, SystemSetting, User
from app.services.attendance_policy import get_attendance_policy
from app.services.instructional_calendar import daterange, load_events

SETTING_KEY = "leave_allowance"


class LeaveAllowance(BaseModel):
    """Paid days a year of each leave type; None = no limit."""
    model_config = ConfigDict(extra="forbid")
    sick: Optional[int] = Field(12, ge=0, le=366)
    family: Optional[int] = Field(12, ge=0, le=366)
    official: Optional[int] = Field(None, ge=0, le=366)
    other: Optional[int] = Field(0, ge=0, le=366)


async def get_allowance(db) -> LeaveAllowance:
    value = (await db.execute(select(SystemSetting.value).where(SystemSetting.key == SETTING_KEY))).scalar()
    return LeaveAllowance.model_validate(value) if value else LeaveAllowance()


async def save_allowance(db, allowance: LeaveAllowance, actor: User) -> None:
    """Counts for the whole year at once; finished payslips stay as they are."""
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == SETTING_KEY).with_for_update())).scalars().first()
    if row is None:
        row = SystemSetting(key=SETTING_KEY, category="hr", data_type="json", is_active=True,
                            description="Paid days of leave a year for staff, by type")
        db.add(row)
    row.value, row.updated_by = allowance.model_dump(), actor.id
    await db.flush()


async def working_days(db, start: date, end: date) -> set[date]:
    """Days the whole university is open: no weekly day off and no holiday for everyone."""
    policy = await get_attendance_policy(db)
    closed = [e for e in await load_events(db, start, end, types=("holiday",)) if e.faculty_id is None and e.subject_id is None and e.is_full_day]
    return {d for d in daterange(start, end) if d.weekday() not in policy.weekly_off_days and not any(e.covers_date(d) for e in closed)}


def _count(leaves: Iterable[LeaveRequest], open_days: set[date], allowance: LeaveAllowance) -> tuple[dict[str, int], dict[int, list[date]]]:
    """One person's leave in one year → days used by type, and the unpaid days of each request."""
    used: dict[str, int] = defaultdict(int)
    unpaid: dict[int, list[date]] = defaultdict(list)
    for leave in sorted(leaves, key=lambda x: (x.start_date, x.id)):
        most = getattr(allowance, leave.leave_type)
        for d in daterange(leave.start_date, leave.end_date):
            if d in open_days:
                used[leave.leave_type] += 1
                if most is not None and used[leave.leave_type] > most:
                    unpaid[leave.id].append(d)
    return used, unpaid


def _year(year: int) -> tuple[date, date]:
    return date(year, 1, 1), date(year, 12, 31)


async def balance(db, mine: Any, year: int) -> list[dict[str, Any]]:
    """Days used and allowed by type; ``mine`` picks the person's requests."""
    start, end = _year(year)
    leaves = (await db.execute(select(LeaveRequest).where(
        mine, LeaveRequest.status == "approved", LeaveRequest.start_date <= end, LeaveRequest.end_date >= start))).scalars().all()
    allowance = await get_allowance(db)
    used, _ = _count(leaves, await working_days(db, start, end), allowance)
    return [{"leave_type": kind, "allowed": allowed, "used": used[kind]} for kind, allowed in allowance.model_dump().items()]


async def cost(db, leave: LeaveRequest) -> dict[str, int]:
    """Working days of this request, and how many of them are unpaid (would be, while it waits)."""
    mine = LeaveRequest.teacher_id == leave.teacher_id if leave.teacher_id else LeaveRequest.staff_id == leave.staff_id
    days = unpaid = 0
    allowance = await get_allowance(db)
    for year in range(leave.start_date.year, leave.end_date.year + 1):
        start, end = _year(year)
        others = (await db.execute(select(LeaveRequest).where(
            mine, LeaveRequest.status == "approved", LeaveRequest.id != leave.id,
            LeaveRequest.start_date <= end, LeaveRequest.end_date >= start))).scalars().all()
        open_days = await working_days(db, start, end)
        days += sum(d in open_days for d in daterange(leave.start_date, leave.end_date))
        unpaid += len(_count([*others, leave], open_days, allowance)[1].get(leave.id, []))
    return {"working_days": days, "unpaid_days": unpaid}


async def unpaid_days(db, start: date, end: date) -> dict[tuple[str, int], set[date]]:
    """Unpaid days of everybody from ``start`` to ``end`` (in one year): ("teacher" | "staff", id) → days."""
    first, _ = _year(start.year)
    leaves = (await db.execute(select(LeaveRequest).where(
        LeaveRequest.student_id.is_(None), LeaveRequest.status == "approved",
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= first))).scalars().all()
    people: dict[tuple[str, int], list[LeaveRequest]] = defaultdict(list)
    for leave in leaves:
        people[("teacher", leave.teacher_id) if leave.teacher_id else ("staff", leave.staff_id)].append(leave)
    allowance, open_days = await get_allowance(db), await working_days(db, first, end)
    out = {}
    for who, mine in people.items():
        if days := {d for unpaid in _count(mine, open_days, allowance)[1].values() for d in unpaid if d >= start}:
            out[who] = days
    return out
