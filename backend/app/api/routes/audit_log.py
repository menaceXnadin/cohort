"""Read the change log (written by ``app.services.audit_log``)."""
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core import permissions
from app.core.clock import combine_local
from app.core.database import get_db
from app.core.sql_utils import in_ids
from app.models import AuditLog, Faculty, Subject, Teacher
from app.services import audit_log

router = APIRouter(prefix="/audit-log", tags=["Change log"])

# Id columns shown by name instead of number.
_REFERENCES = {"faculty_id": Faculty, "subject_id": Subject, "teacher_id": Teacher}


class AuditEntry(BaseModel):
    id: int
    created_at: datetime
    actor_user_id: Optional[int]
    actor_name: str
    actor_role: Optional[str]
    action: str
    entity_type: str
    entity_id: Optional[int]
    summary: str
    changes: Optional[Dict[str, Dict[str, Any]]]


class AuditPage(BaseModel):
    items: List[AuditEntry]
    next_before_id: Optional[int]  # pass as before_id for the next (older) page; null = no more
    names: Dict[str, Dict[str, str]]  # {"faculty_id": {"3": "Science"}} for ids used in `changes`


async def _reference_names(db: AsyncSession, rows: List[AuditLog]) -> Dict[str, Dict[str, str]]:
    names: Dict[str, Dict[str, str]] = {}
    for field, model in _REFERENCES.items():
        ids = {v for r in rows for v in ((r.changes or {}).get(field) or {}).values() if isinstance(v, int)}
        if ids:
            found = await db.execute(select(model.id, model.name).where(in_ids(model.id, ids)))
            names[field] = {str(i): name for i, name in found}
    return names


@router.get("", response_model=AuditPage)
async def list_audit_log(
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    actor_user_id: Optional[int] = None,
    action: Optional[str] = None,
    q: Optional[str] = Query(None, max_length=100, description="Text in the summary or the actor's name"),
    from_date: Optional[date] = Query(None, alias="from"),
    to_date: Optional[date] = Query(None, alias="to"),
    before_id: Optional[int] = None,
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user=Depends(require_permission(permissions.VIEW_AUDIT_LOG)),
):
    """Changes, newest first. Dates are whole campus days, both included."""
    if entity_type and entity_type not in audit_log.ENTITY_TYPES:
        raise HTTPException(status_code=422, detail="Unknown entity_type")
    if action and action not in audit_log.ACTIONS:
        raise HTTPException(status_code=422, detail="Unknown action")

    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit + 1)
    for column, value in ((AuditLog.entity_type, entity_type), (AuditLog.entity_id, entity_id),
                          (AuditLog.actor_user_id, actor_user_id), (AuditLog.action, action)):
        if value is not None and value != "":
            query = query.where(column == value)
    if q and q.strip():
        term = q.strip()
        query = query.where(AuditLog.summary.icontains(term, autoescape=True)
                            | AuditLog.actor_name.icontains(term, autoescape=True))
    if from_date:
        query = query.where(AuditLog.created_at >= combine_local(from_date, time.min))
    if to_date:
        query = query.where(AuditLog.created_at < combine_local(to_date + timedelta(days=1), time.min))
    if before_id is not None:
        query = query.where(AuditLog.id < before_id)

    rows = list((await db.execute(query)).scalars())
    more, rows = len(rows) > limit, rows[:limit]
    return AuditPage(
        items=[AuditEntry.model_validate(r, from_attributes=True) for r in rows],
        next_before_id=rows[-1].id if more else None,
        names=await _reference_names(db, rows),
    )
