"""What the material and assignment routes share."""
from pathlib import Path

from fastapi import Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import admin_permissions, get_teacher_for_user, has_role
from app.core import permissions
from app.models import User
from app.services.results import ClassKey, Viewer


def class_key(term_id: int, faculty_id: int, semester: int = Query(ge=1, le=8), subject_id: int = Query()) -> ClassKey:
    return ClassKey(term_id, faculty_id, semester, subject_id)


async def class_viewer(db: AsyncSession, user: User) -> Viewer:
    if has_role(user, "admin"):
        return Viewer(user.id, None, True, permissions.MANAGE_ACADEMICS in await admin_permissions(db, user))
    teacher = await get_teacher_for_user(db, user)
    return Viewer(user.id, teacher.id if teacher else None, False, False)


def download_response(path: Path, name: str) -> FileResponse:
    """Always a download: browsers never run or show the file."""
    return FileResponse(path, filename=name, media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
