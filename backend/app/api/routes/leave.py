"""Leave requests of students and teachers (DOMAIN_RULES §5b)."""
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_current_user, get_student_for_user, get_teacher_for_user, has_role, require_permission,
)
from app.core import permissions
from app.core.database import get_db
from app.models import User
from app.services import leave
from app.services.domain_errors import DomainError

router = APIRouter(prefix="/leave", tags=["leave"])

manage_leave = require_permission(permissions.MANAGE_LEAVE)
Status = Literal["pending", "approved", "rejected", "cancelled"]


def _tidy(value: Optional[str]) -> Optional[str]:
    return (value or "").strip() or None


class LeaveBody(BaseModel):
    leave_type: Literal["sick", "family", "official", "other"]
    start_date: date
    end_date: date
    reason: str = Field(max_length=1000)

    @field_validator("reason")
    @classmethod
    def required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Give a reason")
        return value.strip()


class DecisionBody(BaseModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=500)

    _tidy = field_validator("note")(_tidy)


class CancelBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Give a reason")
        return value.strip()


async def get_person(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> leave.Person:
    """The student or teacher asking for leave."""
    if has_role(user, "student") and (student := await get_student_for_user(db, user)):
        return leave.Person(user, student.id, None)
    if has_role(user, "teacher") and (teacher := await get_teacher_for_user(db, user)):
        return leave.Person(user, None, teacher.id)
    raise HTTPException(status_code=403, detail="Only students and teachers can ask for leave")


async def _commit(db: AsyncSession, change):
    """Run a change and commit it; a refused one leaves nothing behind."""
    try:
        result = await change
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


@router.post("")
async def request_leave(body: LeaveBody, person: leave.Person = Depends(get_person), db: AsyncSession = Depends(get_db)):
    made = await _commit(db, leave.request(db, person, leave_type=body.leave_type, start=body.start_date,
                                           end=body.end_date, reason=body.reason))
    return {"id": made.id, "status": made.status}


@router.get("/me")
async def my_leave(skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                   person: leave.Person = Depends(get_person), db: AsyncSession = Depends(get_db)):
    return await leave.list_mine(db, person, skip=skip, limit=limit)


@router.post("/{leave_id}/withdraw")
async def withdraw_leave(leave_id: int, person: leave.Person = Depends(get_person), db: AsyncSession = Depends(get_db)):
    done = await _commit(db, leave.withdraw(db, person, leave_id))
    return {"id": done.id, "status": done.status}


@router.get("")
async def list_leave(status: Optional[Status] = None, role: Optional[Literal["student", "teacher", "staff"]] = None,
                     search: Optional[str] = Query(None, max_length=100), skip: int = Query(0, ge=0),
                     limit: int = Query(50, ge=1, le=200), _: User = Depends(manage_leave), db: AsyncSession = Depends(get_db)):
    """All requests. Reasons can be medical, so reading them needs the permission too."""
    return await leave.list_all(db, status=status, role=role, search=_tidy(search), skip=skip, limit=limit)


@router.get("/{leave_id}")
async def view_leave(leave_id: int, _: User = Depends(manage_leave), db: AsyncSession = Depends(get_db)):
    try:
        return await leave.view(db, leave_id)
    except DomainError as err:
        raise err.to_http_exception()


@router.post("/{leave_id}/decision")
async def decide_leave(leave_id: int, body: DecisionBody, admin: User = Depends(manage_leave), db: AsyncSession = Depends(get_db)):
    done, changed = await _commit(db, leave.decide(db, leave_id, approve=body.approve, note=body.note, actor=admin))
    return {"id": done.id, "status": done.status, "records_changed": changed}


@router.post("/{leave_id}/cancel")
async def cancel_leave(leave_id: int, body: CancelBody, admin: User = Depends(manage_leave), db: AsyncSession = Depends(get_db)):
    done, changed = await _commit(db, leave.cancel(db, leave_id, reason=body.reason, actor=admin))
    return {"id": done.id, "status": done.status, "records_changed": changed}
