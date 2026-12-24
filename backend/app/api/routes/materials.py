"""Course materials: files and links for a class (DOMAIN_RULES §11)."""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    admin_permissions, get_current_student, get_current_user, get_student_for_user, get_teacher_for_user, has_role,
    require_staff, require_teacher_or_admin,
)
from app.core import permissions
from app.core.database import get_db
from app.models import Student, User
from app.services import materials
from app.services.domain_errors import DomainError
from app.services.results import ClassKey, Viewer

router = APIRouter(prefix="/materials", tags=["materials"])

edit_materials = require_staff(permissions.MANAGE_ACADEMICS)
MAX_DESCRIPTION = 2000


class MaterialRequest(BaseModel):
    title: str = Field(max_length=300)
    description: Optional[str] = Field(None, max_length=MAX_DESCRIPTION)
    url: Optional[str] = Field(None, max_length=materials.MAX_URL + 1)


def _class_key(term_id: int, faculty_id: int, semester: int = Query(ge=1, le=8), subject_id: int = Query()) -> ClassKey:
    return ClassKey(term_id, faculty_id, semester, subject_id)


async def _viewer(db: AsyncSession, user: User) -> Viewer:
    if has_role(user, "admin"):
        return Viewer(user.id, None, True, permissions.MANAGE_ACADEMICS in await admin_permissions(db, user))
    teacher = await get_teacher_for_user(db, user)
    return Viewer(user.id, teacher.id if teacher else None, False, False)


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
    """Classes of a term with how many materials they have (teachers: their own)."""
    return await materials.list_classes(db, await _viewer(db, user), term_id=term_id, faculty_id=faculty_id,
                                        semester=semester, skip=skip, limit=limit)


@router.get("/me")
async def my_materials(term_id: Optional[int] = None, student: Student = Depends(get_current_student),
                       db: AsyncSession = Depends(get_db)):
    """The student's subjects of a term with their materials."""
    return await materials.materials_of_student(db, student, term_id)


@router.get("")
async def get_class(key: ClassKey = Depends(_class_key), user: User = Depends(require_teacher_or_admin),
                    db: AsyncSession = Depends(get_db)):
    try:
        return await materials.class_view(db, key, await _viewer(db, user))
    except DomainError as err:
        raise err.to_http_exception()


@router.post("")
async def add_material(
    term_id: int = Form(),
    faculty_id: int = Form(),
    semester: int = Form(ge=1, le=8),
    subject_id: int = Form(),
    title: str = Form(max_length=300),
    description: Optional[str] = Form(None, max_length=MAX_DESCRIPTION),
    url: Optional[str] = Form(None, max_length=materials.MAX_URL + 1),
    file: Optional[UploadFile] = File(None),
    user: User = Depends(edit_materials),
    db: AsyncSession = Depends(get_db),
):
    """Share a file, or a link when there is no file."""
    key, stored = ClassKey(term_id, faculty_id, semester, subject_id), None
    try:
        viewer = await _viewer(db, user)
        await materials.check_can_add(db, key, viewer)
        if file is not None:
            stored = await materials.store_file(file.filename, file.file, file.size or 0)
        material = materials.new_material(db, key, viewer, title=title, description=description, url=url, file=stored)
        await db.commit()
        return {"id": material.id}
    except BaseException as err:
        await db.rollback()
        await materials.delete_file(stored and stored["stored_name"])
        if isinstance(err, DomainError):
            raise err.to_http_exception()
        raise


@router.put("/{material_id}")
async def change_material(material_id: int, data: MaterialRequest, user: User = Depends(edit_materials),
                          db: AsyncSession = Depends(get_db)):
    try:
        await materials.change(db, material_id, await _viewer(db, user), title=data.title, description=data.description,
                               url=data.url)
        await db.commit()
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()
    return {"id": material_id}


@router.delete("/{material_id}")
async def delete_material(material_id: int, user: User = Depends(edit_materials), db: AsyncSession = Depends(get_db)):
    """Delete a material and its file."""
    try:
        stored_name = await materials.remove(db, material_id, await _viewer(db, user))
        await db.commit()
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()
    await materials.delete_file(stored_name)
    return {"message": "Material deleted"}


@router.get("/{material_id}/file")
async def download(material_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The file, for the class's students and staff. Always a download: browsers never run or show it."""
    try:
        if has_role(user, "student"):
            student = await get_student_for_user(db, user)
            if student is None:
                raise DomainError("material_not_found", "This material no longer exists", http_status=404)
            path, name = await materials.file_for(db, material_id, viewer=None, student=student)
        else:
            path, name = await materials.file_for(db, material_id, viewer=await _viewer(db, user), student=None)
    except DomainError as err:
        raise err.to_http_exception()
    await db.commit()  # a slow download must not hold a database connection
    return FileResponse(path, filename=name, media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
