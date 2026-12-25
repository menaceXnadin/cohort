"""Assignments: work set for a class, what students hand in, and marks (DOMAIN_RULES §12)."""
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.class_content import class_key, class_viewer, download_response
from app.api.dependencies import (
    get_current_student, get_current_user, get_student_for_user, has_role, require_staff, require_teacher_or_admin,
)
from app.core import permissions
from app.core.database import get_db
from app.models import Student, User
from app.services import assignments, class_content
from app.services.assignments import FOLDER, Terms
from app.services.domain_errors import DomainError
from app.services.results import ClassKey

router = APIRouter(prefix="/assignments", tags=["assignments"])

edit_assignments = require_staff(permissions.MANAGE_ACADEMICS)
MAX_INSTRUCTIONS = 10_000
Marks = Field(None, max_digits=6, decimal_places=2)


class AssignmentRequest(BaseModel):
    title: str = Field(max_length=300)
    instructions: Optional[str] = Field(None, max_length=MAX_INSTRUCTIONS)
    due_at: datetime  # without a zone: local time
    allow_late: bool = True
    max_marks: Optional[Decimal] = Marks


class MarkRequest(BaseModel):
    marks: Optional[Decimal] = Marks
    feedback: Optional[str] = Field(None, max_length=5000)
    seen_submitted_at: Optional[AwareDatetime] = None


async def _refuse(db: AsyncSession, err: BaseException, stored: list) -> None:
    """Undo everything, including the files already saved."""
    await db.rollback()
    for file in stored:
        await class_content.delete_file(FOLDER, file["stored_name"])
    if isinstance(err, DomainError):
        raise err.to_http_exception()
    raise err


@router.get("/classes")
async def list_classes(
    term_id: Optional[int] = None,
    faculty_id: Optional[int] = None,
    semester: Optional[int] = Query(None, ge=1, le=8),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(require_teacher_or_admin),
    db: AsyncSession = Depends(get_db),
):
    """Classes of a term with how many assignments they have (teachers: their own)."""
    return await assignments.list_classes(db, await class_viewer(db, user), term_id=term_id, faculty_id=faculty_id,
                                          semester=semester, skip=skip, limit=limit)


@router.get("/me")
async def my_assignments(term_id: Optional[int] = None, student: Student = Depends(get_current_student),
                         db: AsyncSession = Depends(get_db)):
    """The student's subjects of a term with their assignments, own work and marks."""
    return await assignments.assignments_of_student(db, student, term_id)


@router.get("")
async def get_class(key: ClassKey = Depends(class_key), user: User = Depends(require_teacher_or_admin),
                    db: AsyncSession = Depends(get_db)):
    try:
        return await assignments.class_view(db, key, await class_viewer(db, user))
    except DomainError as err:
        raise err.to_http_exception()


@router.post("")
async def add_assignment(
    term_id: int = Form(),
    faculty_id: int = Form(),
    semester: int = Form(ge=1, le=8),
    subject_id: int = Form(),
    title: str = Form(max_length=300),
    instructions: Optional[str] = Form(None, max_length=MAX_INSTRUCTIONS),
    due_at: datetime = Form(),
    allow_late: bool = Form(True),
    max_marks: Optional[Decimal] = Form(None, max_digits=6, decimal_places=2),
    file: Optional[UploadFile] = File(None),
    user: User = Depends(edit_assignments),
    db: AsyncSession = Depends(get_db),
):
    """Set work for a class, with an optional file. The class is notified."""
    stored: list = []
    terms = Terms(title, instructions, due_at, allow_late, max_marks)
    try:
        cls = await assignments.check_can_add(db, ClassKey(term_id, faculty_id, semester, subject_id),
                                              await class_viewer(db, user), terms)
        if file is not None:
            stored.append(await class_content.store_file(FOLDER, file.filename, file.file, file.size or 0))
        assignment = await assignments.add(db, cls, user, terms, stored[0] if stored else None)
        await db.commit()
        return {"id": assignment.id}
    except BaseException as err:
        await _refuse(db, err, stored)


@router.put("/{assignment_id}")
async def change_assignment(assignment_id: int, data: AssignmentRequest, user: User = Depends(edit_assignments),
                            db: AsyncSession = Depends(get_db)):
    """Change everything but the file. A new due time is announced to the class."""
    try:
        await assignments.change(db, assignment_id, await class_viewer(db, user), user, Terms(**data.model_dump()))
        await db.commit()
    except DomainError as err:
        await _refuse(db, err, [])
    return {"id": assignment_id}


@router.delete("/{assignment_id}")
async def delete_assignment(assignment_id: int, user: User = Depends(edit_assignments), db: AsyncSession = Depends(get_db)):
    """Delete an assignment without handed-in work or marks."""
    try:
        stored_name = await assignments.remove(db, assignment_id, await class_viewer(db, user))
        await db.commit()
    except DomainError as err:
        await _refuse(db, err, [])
    await class_content.delete_file(FOLDER, stored_name)
    return {"message": "Assignment deleted"}


@router.get("/{assignment_id}/submissions")
async def get_submissions(assignment_id: int, user: User = Depends(require_teacher_or_admin), db: AsyncSession = Depends(get_db)):
    """Everyone in the class with what they handed in and their marks."""
    try:
        return await assignments.submissions(db, assignment_id, await class_viewer(db, user))
    except DomainError as err:
        raise err.to_http_exception()


@router.get("/{assignment_id}/submissions/{student_id}")
async def get_student_work(assignment_id: int, student_id: int, user: User = Depends(require_teacher_or_admin),
                           db: AsyncSession = Depends(get_db)):
    """The text and files of one student."""
    try:
        return await assignments.student_work(db, assignment_id, student_id, await class_viewer(db, user))
    except DomainError as err:
        raise err.to_http_exception()


@router.put("/{assignment_id}/submissions/{student_id}/mark")
async def mark_work(assignment_id: int, student_id: int, data: MarkRequest, user: User = Depends(edit_assignments),
                    db: AsyncSession = Depends(get_db)):
    """Give or correct marks and feedback. The student sees them at once and can't change the work any more."""
    try:
        await assignments.mark(db, assignment_id, student_id, await class_viewer(db, user), user, marks=data.marks,
                               feedback=data.feedback, seen=data.seen_submitted_at)
        await db.commit()
    except DomainError as err:
        await _refuse(db, err, [])
    return {"message": "Saved"}


@router.delete("/{assignment_id}/submissions/{student_id}/mark")
async def take_mark_back(assignment_id: int, student_id: int, user: User = Depends(edit_assignments),
                         db: AsyncSession = Depends(get_db)):
    """Remove the mark, so that the student can hand in again."""
    try:
        await assignments.unmark(db, assignment_id, student_id, await class_viewer(db, user))
        await db.commit()
    except DomainError as err:
        await _refuse(db, err, [])
    return {"message": "Mark removed"}


@router.post("/{assignment_id}/submission")
async def hand_in(
    assignment_id: int,
    text: Optional[str] = Form(None),
    keep: List[int] = Form([], max_length=assignments.MAX_FILES),
    files: List[UploadFile] = File([]),
    student: Student = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Hand in a text and files, or replace what was handed in (``keep``: ids of earlier files to keep)."""
    stored: list = []
    try:
        await assignments.check_can_hand_in(db, assignment_id, student)
        assignments.check_upload(text, [f.size or 0 for f in files])
        for file in files:
            stored.append(await class_content.store_file(FOLDER, file.filename, file.file, file.size or 0))
        unused = await assignments.hand_in(db, assignment_id, student, text=text, keep=keep, files=stored)
        await db.commit()
    except BaseException as err:
        await _refuse(db, err, stored)
    for stored_name in unused:
        await class_content.delete_file(FOLDER, stored_name)
    return {"message": "Handed in"}


async def _download(db: AsyncSession, user: User, find, item_id: int):
    try:
        if has_role(user, "student"):
            student = await get_student_for_user(db, user)
            if student is None:
                raise DomainError("file_not_found", "This file no longer exists", http_status=404)
            path, name = await find(db, item_id, viewer=None, student=student)
        else:
            path, name = await find(db, item_id, viewer=await class_viewer(db, user), student=None)
    except DomainError as err:
        raise err.to_http_exception()
    await db.commit()  # a slow download must not hold a database connection
    return download_response(path, name)


@router.get("/{assignment_id}/file")
async def download_task(assignment_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The file with the task, for the class's students and staff."""
    return await _download(db, user, assignments.task_file, assignment_id)


@router.get("/files/{file_id}")
async def download_submission_file(file_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """A handed-in file, for the student who handed it in and the class's staff."""
    return await _download(db, user, assignments.submission_file, file_id)
