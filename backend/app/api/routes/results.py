"""Results: marks entry, publishing and what students see (DOMAIN_RULES §10)."""
from decimal import Decimal
from typing import Awaitable, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    admin_permissions, get_current_student, get_teacher_for_user, has_role, require_admin_role, require_permission,
    require_staff, require_teacher_or_admin,
)
from app.core import permissions
from app.core.database import get_db
from app.models import Student, SubjectRetake, User
from app.services import grading, results, retakes
from app.services.domain_errors import DomainError, not_found
from app.services.results import ClassKey, Viewer

router = APIRouter(prefix="/results", tags=["results"])

write_marks = require_staff(permissions.MANAGE_RESULTS)
manage_results = require_permission(permissions.MANAGE_RESULTS)


class ClassRef(BaseModel):
    term_id: int
    faculty_id: int
    semester: int = Field(ge=1, le=8)
    subject_id: int

    def key(self) -> ClassKey:
        return ClassKey(self.term_id, self.faculty_id, self.semester, self.subject_id)


class MarkEntry(BaseModel):
    student_id: int
    internal_marks: Optional[Decimal] = Field(None, ge=0, le=1000, decimal_places=2)
    final_marks: Optional[Decimal] = Field(None, ge=0, le=1000, decimal_places=2)
    final_absent: bool = False


class MarksRequest(ClassRef):
    entries: List[MarkEntry] = Field(min_length=1, max_length=2000)


class ReturnRequest(ClassRef):
    reason: str = Field(min_length=3, max_length=500)


class RetakeRequest(ClassRef):
    student_id: int


async def _viewer(db: AsyncSession, user: User) -> Viewer:
    if has_role(user, "admin"):
        return Viewer(user.id, None, True, permissions.MANAGE_RESULTS in await admin_permissions(db, user))
    teacher = await get_teacher_for_user(db, user)
    return Viewer(user.id, teacher.id if teacher else None, False, False)


async def _change(db: AsyncSession, key: ClassKey, viewer: Viewer, change: Awaitable[None]) -> dict:
    """Run a change, commit it and return the sheet as it is now."""
    try:
        await change
        await db.commit()
        return await results.sheet_view(db, key, viewer)
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


@router.get("/classes")
async def list_classes(
    term_id: Optional[int] = None,
    faculty_id: Optional[int] = None,
    semester: Optional[int] = Query(None, ge=1, le=8),
    status: Optional[Literal["not_started", "draft", "submitted", "published"]] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(require_teacher_or_admin),
    db: AsyncSession = Depends(get_db),
):
    """Classes of a term and the state of their marks. Teachers get the classes they teach."""
    return await results.list_classes(db, await _viewer(db, user), term_id=term_id, faculty_id=faculty_id,
                                      semester=semester, status=status, skip=skip, limit=limit)


@router.get("/sheet")
async def get_sheet(ref: ClassRef = Depends(), user: User = Depends(require_teacher_or_admin),
                    db: AsyncSession = Depends(get_db)):
    """The students of a class with their marks."""
    try:
        return await results.sheet_view(db, ref.key(), await _viewer(db, user))
    except DomainError as err:
        raise err.to_http_exception()


@router.put("/sheet")
async def save_marks(data: MarksRequest, user: User = Depends(write_marks), db: AsyncSession = Depends(get_db)):
    """Save marks; only the students sent are changed."""
    viewer = await _viewer(db, user)
    return await _change(db, data.key(), viewer, results.save_marks(db, data.key(), data.entries, viewer))


@router.post("/sheet/submit")
async def submit(data: ClassRef, user: User = Depends(write_marks), db: AsyncSession = Depends(get_db)):
    """Hand the marks in for publishing. Every student of the class needs marks."""
    viewer = await _viewer(db, user)
    return await _change(db, data.key(), viewer, results.submit(db, data.key(), viewer))


@router.post("/sheet/publish")
async def publish(data: ClassRef, user: User = Depends(manage_results), db: AsyncSession = Depends(get_db)):
    """Show the results to the students."""
    viewer = await _viewer(db, user)
    return await _change(db, data.key(), viewer, results.publish(db, data.key(), viewer))


@router.post("/sheet/return")
async def send_back(data: ReturnRequest, user: User = Depends(manage_results), db: AsyncSession = Depends(get_db)):
    """Open submitted or published marks for changes again."""
    viewer = await _viewer(db, user)
    return await _change(db, data.key(), viewer, results.send_back(db, data.key(), data.reason.strip(), viewer))


@router.get("/me")
async def my_results(student: Student = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    """Published results, CGPA and the retakes still to come."""
    return {**await results.transcript(db, student),
            "retakes": await retakes.registrations(db, SubjectRetake.student_id == student.id)}


@router.get("/students/{student_id}")
async def results_of_student(student_id: int, _: User = Depends(require_admin_role), db: AsyncSession = Depends(get_db)):
    student = await db.get(Student, student_id)
    if student is None:
        raise not_found("student").to_http_exception()
    return {**await results.transcript(db, student),
            "retakes": await retakes.registrations(db, SubjectRetake.student_id == student.id)}


@router.get("/retakes")
async def list_retakes(
    faculty_id: Optional[int] = None,
    registered: Optional[bool] = None,
    search: str = Query("", max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(require_admin_role),
    db: AsyncSession = Depends(get_db),
):
    """Subjects students failed and haven't passed since, with the retake they are registered for."""
    return await retakes.list_unpassed(db, faculty_id=faculty_id, registered=registered, search=search.strip(),
                                       skip=skip, limit=limit)


@router.get("/retakes/classes")
async def retake_classes(subject_id: int, _: User = Depends(require_admin_role), db: AsyncSession = Depends(get_db)):
    """Classes a subject can be retaken with, in the current and upcoming terms."""
    return await retakes.classes_for(db, subject_id)


@router.post("/retakes")
async def register_retake(data: RetakeRequest, user: User = Depends(manage_results), db: AsyncSession = Depends(get_db)):
    try:
        retake = await retakes.register(db, data.student_id, data.key(), actor_id=user.id)
        await db.commit()
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()
    return {"id": retake.id}


@router.delete("/retakes/{retake_id}")
async def cancel_retake(retake_id: int, _: User = Depends(manage_results), db: AsyncSession = Depends(get_db)):
    try:
        await retakes.cancel(db, retake_id)
        await db.commit()
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()
    return {"message": "Retake cancelled"}


@router.get("/grading-rules")
async def get_grading_rules(_: User = Depends(require_teacher_or_admin), db: AsyncSession = Depends(get_db)):
    return (await grading.get_rules(db)).to_json()


@router.put("/grading-rules")
async def update_grading_rules(rules: grading.GradingRules, user: User = Depends(manage_results),
                               db: AsyncSession = Depends(get_db)):
    """Applies to sheets that aren't published yet."""
    await grading.save_rules(db, rules, actor_id=user.id)
    await db.commit()
    return rules.to_json()
