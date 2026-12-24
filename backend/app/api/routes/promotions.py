"""Promoting a faculty's students to the next semester (DOMAIN_RULES §3b)."""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_admin_role, require_permission
from app.core import permissions
from app.core.database import get_db
from app.models import User
from app.services import promotion
from app.services.domain_errors import DomainError

router = APIRouter(prefix="/promotions", tags=["promotions"])


class PromotionRequest(BaseModel):
    repeating_student_ids: list[int] = Field(default_factory=list, max_length=20_000)
    expected_students: int = Field(ge=0, description="`total_students` of the plan the admin looked at")
    accepted_warnings: list[str] = Field(default_factory=list, max_length=10)


@router.get("/{faculty_id}")
async def get_plan(faculty_id: int, _: User = Depends(require_admin_role), db: AsyncSession = Depends(get_db)):
    """What promoting this faculty today would do."""
    try:
        return await promotion.plan(db, faculty_id)
    except DomainError as err:
        raise err.to_http_exception()


@router.get("/{faculty_id}/students")
async def get_class_students(
    faculty_id: int,
    semester: int = Query(ge=1, le=8),
    search: Optional[str] = Query(None, max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(require_admin_role),
    db: AsyncSession = Depends(get_db),
):
    """Students of one class, to choose who repeats."""
    return await promotion.class_students(db, faculty_id, semester, search=(search or "").strip(), skip=skip, limit=limit)


@router.post("/{faculty_id}")
async def promote(
    faculty_id: int,
    body: PromotionRequest,
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db),
):
    """Move every class of the faculty up a semester from today; the last one graduates."""
    try:
        result = await promotion.promote(
            db, faculty_id, repeating=body.repeating_student_ids, expected_students=body.expected_students,
            accepted_warnings=body.accepted_warnings, actor_id=current_user.id)
    except DomainError as err:
        raise err.to_http_exception()
    await db.commit()
    return result
