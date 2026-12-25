"""Course materials (DOMAIN_RULES §11): the only writer of ``course_materials`` and its files.

A material is a file or a link for one class (term, faculty, semester, subject). The class's
teachers add and change them until the term's timetable is out of use; an admin with
``manage_academics`` always can. Students see the materials of the classes they were in, and of
subjects they retake, once the term has started. Functions flush at most; the caller commits, and
deletes a file only after the commit (``delete_file``).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.models import CourseMaterial, Student, User
from app.services import class_content
from app.services.class_content import class_of, clean_title, editable_class, error, may_open, open_class
from app.services.results import ClassKey, Viewer

FOLDER = "materials"  # in UPLOAD_DIR
MAX_PER_CLASS = 200
MAX_URL = 2000


def _link(value: Optional[str]) -> str:
    url = (value or "").strip()
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname) and not re.search(r"\s", url)
    except ValueError:
        valid = False
    if not valid or len(url) > MAX_URL:
        raise error("invalid_link", "Enter a full web address that starts with https:// or http://", 422)
    return url


# ---------------------------------------------------------------------------- staff


async def _find(db, material_id: int) -> CourseMaterial:
    material = await db.get(CourseMaterial, material_id)
    if material is None:
        raise error("material_not_found", "This material no longer exists", 404)
    return material


def _view(material: CourseMaterial, author: Optional[str]) -> dict[str, Any]:
    return {"id": material.id, "title": material.title, "description": material.description, "url": material.url,
            "file_name": material.file_name, "size_bytes": material.size_bytes,
            "created_at": material.created_at.isoformat(), "created_by": author}


async def _materials(db, *where: Any) -> list[tuple[CourseMaterial, Optional[str]]]:
    rows = await db.execute(select(CourseMaterial, User.full_name).outerjoin(User, User.id == CourseMaterial.created_by)
                            .where(*where).order_by(CourseMaterial.created_at.desc(), CourseMaterial.id.desc()))
    return [tuple(r) for r in rows.all()]


async def class_view(db, key: ClassKey, viewer: Viewer) -> dict[str, Any]:
    """A class with its materials, newest first."""
    cls = await open_class(db, key, viewer, CourseMaterial)
    return {**cls.view(),
            "materials": [_view(m, author) for m, author in await _materials(db, *key.matches(CourseMaterial))]}


async def check_can_add(db, key: ClassKey, viewer: Viewer) -> None:
    """Refuse before a file is stored."""
    await editable_class(db, key, viewer, CourseMaterial)
    count = (await db.execute(select(func.count(CourseMaterial.id)).where(*key.matches(CourseMaterial)))).scalar_one()
    if count >= MAX_PER_CLASS:
        raise error("too_many_materials", f"A class can have at most {MAX_PER_CLASS} materials. Delete some first")


def new_material(db, key: ClassKey, viewer: Viewer, *, title: Optional[str], description: Optional[str],
                 url: Optional[str] = None, file: Optional[dict[str, Any]] = None) -> CourseMaterial:
    """Add a link or a stored file. Call ``check_can_add`` first."""
    material = CourseMaterial(**key._asdict(), title=clean_title(title), description=(description or "").strip() or None,
                              created_by=viewer.user_id, **(file or {"url": _link(url)}))
    db.add(material)
    return material


async def change(db, material_id: int, viewer: Viewer, *, title: str, description: Optional[str], url: Optional[str]) -> None:
    """Correct the texts of a material, and the address of a link."""
    material = await _find(db, material_id)
    await editable_class(db, class_of(material), viewer, CourseMaterial)
    material.title = clean_title(title)
    material.description = (description or "").strip() or None
    if material.url is not None:
        material.url = _link(url)


async def remove(db, material_id: int, viewer: Viewer) -> Optional[str]:
    """Delete a material; returns the stored file to delete after the commit."""
    material = await _find(db, material_id)
    await editable_class(db, class_of(material), viewer, CourseMaterial)
    await db.delete(material)
    return material.stored_name


# ---------------------------------------------------------------------------- students


async def materials_of_student(db, student: Student, term_id: Optional[int]) -> dict[str, Any]:
    """The student's subjects of a term (default: the newest one they were in a class), with their materials."""
    async def load(where) -> list[tuple[CourseMaterial, dict[str, Any]]]:
        return [(m, _view(m, author)) for m, author in await _materials(db, where)]

    return await class_content.subjects_of_student(db, student, term_id, CourseMaterial, load, label="materials")


async def list_classes(db, viewer: Viewer, **filters: Any) -> dict[str, Any]:
    """Classes of a term with how many materials they have."""
    return await class_content.list_classes(db, viewer, CourseMaterial, label="materials", **filters)


async def file_for(db, material_id: int, *, viewer: Optional[Viewer], student: Optional[Student]) -> tuple[Path, str]:
    """Where the file is and its name, if this person may open it."""
    material = await _find(db, material_id)
    if not await may_open(db, class_of(material), CourseMaterial, viewer=viewer, student=student):
        raise error("material_not_found", "This material no longer exists", 404)
    if material.stored_name is None:
        raise error("not_a_file", "This material is a link", 409)
    return await class_content.stored_file(FOLDER, material.stored_name), material.file_name
