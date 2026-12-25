"""What is printed on ID cards of students and staff (DOMAIN_RULES §19). Reads only: Cohort keeps no
list of printed cards. Only people with a photo get one."""
from __future__ import annotations

import asyncio
import base64
import io
from datetime import timedelta
from typing import Any, Optional, Sequence

from PIL import Image, ImageOps
from sqlalchemy import func, select

from app.core.clock import app_today
from app.models import Faculty, Staff, StaffPhoto, Student, StudentPhoto, User
from app.services import hr
from app.services.domain_errors import invalid

PHOTO = (300, 360)  # 25 × 30 mm at 300 dpi
VALID_DAYS = 365
MISSING_SHOWN = 20


def _small(image: bytes) -> str:
    """The photo cut to the frame on the card, as a data URL."""
    out = io.BytesIO()
    with Image.open(io.BytesIO(image)) as picture:
        # Faces are above the middle of a portrait
        ImageOps.fit(picture.convert("RGB"), PHOTO, centering=(0.5, 0.35)).save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


async def _page(db, people, number, name, photo_at, order: Sequence[Any], skip: int, limit: int) -> tuple[dict[str, Any], list]:
    """``people``: a select of everybody asked for → the head of the answer, and the rows that get a card."""
    total = (await db.execute(select(func.count()).select_from(people.where(photo_at.isnot(None)).subquery()))).scalar_one()
    without = people.where(photo_at.is_(None))
    count = (await db.execute(select(func.count()).select_from(without.subquery()))).scalar_one()
    missing = (await db.execute(without.with_only_columns(number, name).order_by(*order).limit(MISSING_SHOWN))).all()
    today = app_today()
    head = {"issued_on": today, "suggested_until": today + timedelta(days=VALID_DAYS), "total": total,
            "without_photo": {"total": count, "people": [{"number": n, "name": x} for n, x in missing]}}
    return head, list((await db.execute(people.where(photo_at.isnot(None)).order_by(*order).offset(skip).limit(limit))).all())


async def _photos(db, column, image, ids: list[int]) -> dict[int, str]:
    rows = (await db.execute(select(column, image).where(column.in_(ids)))).all()  # a page at most
    return await asyncio.to_thread(lambda: {i: _small(data) for i, data in rows})


async def students(db, *, student_id: Optional[int], faculty_id: Optional[int], semester: Optional[int], skip: int, limit: int) -> dict[str, Any]:
    """One student, or a class. Nobody who graduated or was removed."""
    if student_id is None and (faculty_id is None or semester is None):
        raise invalid("class_or_student", "Choose a class or a student")
    who = [Student.id == student_id] if student_id is not None else [Student.faculty_id == faculty_id, Student.semester == semester]
    people = (select(Student.id, Student.student_id.label("number"), User.full_name.label("name"), Student.batch, func.coalesce(Faculty.name, Student.faculty).label("faculty"))
              .join(User, User.id == Student.user_id).outerjoin(Faculty, Faculty.id == Student.faculty_id)
              .where(User.is_active.isnot(False), Student.graduated_on.is_(None), *who))
    head, rows = await _page(db, people, Student.student_id, User.full_name, Student.photo_at, [Student.student_id], skip, limit)
    photos = await _photos(db, StudentPhoto.student_id, StudentPhoto.image, [r.id for r in rows])
    return {**head, "cards": [{"id": r.id, "number": r.number, "name": r.name, "title": r.faculty, "detail": f"Batch {r.batch}",
                               "ends_on": None, "photo": photos[r.id]} for r in rows if r.id in photos]}


async def staff(db, *, staff_id: Optional[int], skip: int, limit: int) -> dict[str, Any]:
    """Everybody who works here today or has a contract that starts later, or one of them."""
    today = app_today()
    who = [Staff.id == staff_id] if staff_id is not None else []
    people = (select(Staff.id, Staff.number, hr.name_of.label("name")).outerjoin(User, User.id == Staff.user_id)
              .where(hr.has_contract_from(today), *who))
    head, rows = await _page(db, people, Staff.number, hr.name_of, Staff.photo_at, [hr.name_of, Staff.id], skip, limit)
    ids = [r.id for r in rows]
    photos, contracts = await _photos(db, StaffPhoto.staff_id, StaffPhoto.image, ids), await hr.contracts_of(db, ids)
    cards = []
    for r in rows:
        if r.id in photos:
            _, contract = hr.state_of(contracts[r.id], today)
            # Somebody with a later contract stays beyond the end of this one
            last = contracts[r.id][-1].ends_on
            cards.append({"id": r.id, "number": r.number, "name": r.name, "title": contract.job_title, "detail": contract.department,
                          "ends_on": last, "photo": photos[r.id]})
    return {**head, "cards": cards}
