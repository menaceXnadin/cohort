"""Guardians (DOMAIN_RULES §14).

``/guardians``: the office links them to students (``manage_students``); a student sees who is linked.
``/guardian``: what a guardian sees. These are the only endpoints, with those for their own sign-in,
that a guardian may call. All of them only read, except the one for the guardian's own emails.
"""
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, EmailStr, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_guardian, get_current_student, require_admin_role, require_permission
from app.core import permissions
from app.core.database import get_db
from app.models import Student, SubjectRetake, User
from app.services import fees, guardians, results, retakes
from app.services.attendance_metrics import compute_student_metrics
from app.services.domain_errors import DomainError

router = APIRouter(prefix="/guardians", tags=["guardians"])
portal = APIRouter(prefix="/guardian", tags=["guardians"])

manage_students = require_permission(permissions.MANAGE_STUDENTS)


class GuardianBody(BaseModel):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    email: EmailStr
    relation: Literal["father", "mother", "spouse", "guardian", "other"]
    use_existing: bool = False


class EmailUpdatesBody(BaseModel):
    on: bool


async def _commit(db: AsyncSession, change):
    """Run a change and commit it; a refused one leaves nothing behind."""
    try:
        result = await change
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


def _setup(link: Optional[guardians.SetupLink]) -> dict:
    return {"setup_url": link.url if link else None, "link_expires_at": link.expires_at if link else None}


@router.get("/me")
async def my_guardians(student: Student = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    """Who may see the signed-in student's records."""
    return await guardians.of_student(db, student.id)


@router.get("/students/{student_id}")
async def guardians_of_student(student_id: int, _: User = Depends(require_admin_role), db: AsyncSession = Depends(get_db)):
    return await guardians.of_student(db, student_id)


@router.post("/students/{student_id}")
async def add_guardian(student_id: int, body: GuardianBody, admin: User = Depends(manage_students), db: AsyncSession = Depends(get_db)):
    """``setup_url`` (shown once) is null when the guardian already has an account."""
    link, setup = await _commit(db, guardians.add(
        db, student_id, full_name=body.full_name, email=body.email, relation=body.relation,
        use_existing=body.use_existing, actor_id=admin.id))
    return {"id": link.id, **_setup(setup)}


@router.post("/{link_id}/setup-link")
async def new_setup_link(link_id: int, _: User = Depends(manage_students), db: AsyncSession = Depends(get_db)):
    """A new link to choose a password; earlier ones stop working."""
    return _setup(await _commit(db, guardians.new_setup_link(db, link_id)))


@router.delete("/{link_id}")
async def remove_guardian(link_id: int, _: User = Depends(manage_students), db: AsyncSession = Depends(get_db)):
    await _commit(db, guardians.remove(db, link_id))
    return {"message": "Guardian removed"}


# ------------------------------------------------------------------------------- the guardian's portal


async def _my_student(student_id: int, guardian: User = Depends(get_current_guardian), db: AsyncSession = Depends(get_db)) -> Student:
    try:
        return await guardians.linked_student(db, guardian.id, student_id)
    except DomainError as err:
        raise err.to_http_exception()


@portal.get("/students")
async def my_students(guardian: User = Depends(get_current_guardian), db: AsyncSession = Depends(get_db)):
    return await guardians.students_of(db, guardian.id)


@portal.put("/students/{student_id}/email-updates")
async def set_email_updates(body: EmailUpdatesBody, student: Student = Depends(_my_student),
                            guardian: User = Depends(get_current_guardian), db: AsyncSession = Depends(get_db)):
    """Whether the evening email includes this student."""
    await _commit(db, guardians.set_email_updates(db, guardian, student.id, body.on))
    return {"email_updates": body.on}


@portal.get("/students/{student_id}/attendance")
async def attendance(student: Student = Depends(_my_student), db: AsyncSession = Depends(get_db)):
    """The metrics of the current term, or of the last one between terms."""
    m = (await compute_student_metrics(db, student.id)).to_dict()
    return {key: m[key] for key in ("term", "term_state", "overall", "per_subject", "eligibility", "policy")}


@portal.get("/students/{student_id}/attendance/records")
async def attendance_records(status: Optional[Literal["present", "late", "absent", "excused"]] = None,
                             skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                             student: Student = Depends(_my_student), db: AsyncSession = Depends(get_db)):
    return await guardians.class_history(db, student.id, status=status, skip=skip, limit=limit)


@portal.get("/students/{student_id}/results")
async def student_results(student: Student = Depends(_my_student), db: AsyncSession = Depends(get_db)):
    """The same as ``GET /results/me``: published results only."""
    return {**await results.transcript(db, student),
            "retakes": await retakes.registrations(db, SubjectRetake.student_id == student.id)}


@portal.get("/students/{student_id}/fees")
async def student_fees(student: Student = Depends(_my_student), db: AsyncSession = Depends(get_db)):
    """The same as ``GET /fees/me``."""
    return await fees.account(db, student.id, for_student=True)


@portal.get("/students/{student_id}/fees/payments/{payment_id}")
async def student_receipt(payment_id: int, student: Student = Depends(_my_student), db: AsyncSession = Depends(get_db)):
    try:
        return await fees.receipt(db, payment_id, student_id=student.id)
    except DomainError as err:
        raise err.to_http_exception()
