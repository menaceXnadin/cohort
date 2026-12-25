"""The university's name, address and logo, and ID cards (DOMAIN_RULES §19).

Reading the university is public: it is printed on every document and shown to applicants.
"""
import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core import permissions
from app.core.database import get_db
from app.models import User
from app.services import id_cards, university
from app.services.domain_errors import DomainError
from app.services.university import University

router = APIRouter(tags=["university"])

manage_settings = require_permission(permissions.MANAGE_SETTINGS)


async def _saved(db: AsyncSession, change) -> dict:
    try:
        await change
        await db.commit()
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()
    return await university.get(db)


async def _read(result):
    try:
        return await result
    except DomainError as err:
        raise err.to_http_exception()


@router.get("/university")
async def get_university(db: AsyncSession = Depends(get_db)):
    return await university.get(db)


@router.put("/university")
async def save_university(body: University, admin: User = Depends(manage_settings), db: AsyncSession = Depends(get_db)):
    return await _saved(db, university.save(db, body, admin))


@router.get("/university/logo")
async def get_logo(db: AsyncSession = Depends(get_db)):
    """PNG. Clients add ``logo_at`` to the address, so a new logo isn't hidden by an old copy."""
    return Response(await _read(university.logo(db)), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})


@router.put("/university/logo")
async def set_logo(file: UploadFile = File(), admin: User = Depends(manage_settings), db: AsyncSession = Depends(get_db)):
    if (file.size or 0) > university.MAX_LOGO_BYTES:
        raise DomainError("file_too_large", "The logo is larger than 2 MB", http_status=413).to_http_exception()
    return await _saved(db, university.set_logo(db, await asyncio.to_thread(file.file.read), admin))


@router.delete("/university/logo")
async def remove_logo(admin: User = Depends(manage_settings), db: AsyncSession = Depends(get_db)):
    return await _saved(db, university.remove_logo(db, admin))


@router.get("/id-cards/students")
async def student_cards(student_id: Optional[int] = None, faculty_id: Optional[int] = None, semester: Optional[int] = None,
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        _: User = Depends(require_permission(permissions.MANAGE_STUDENTS)), db: AsyncSession = Depends(get_db)):
    """The cards of a class, or of one student."""
    return await _read(id_cards.students(db, student_id=student_id, faculty_id=faculty_id, semester=semester, skip=skip, limit=limit))


@router.get("/id-cards/staff")
async def staff_cards(staff_id: Optional[int] = None, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      _: User = Depends(require_permission(permissions.MANAGE_HR)), db: AsyncSession = Depends(get_db)):
    return await _read(id_cards.staff(db, staff_id=staff_id, skip=skip, limit=limit))
