"""Course materials (DOMAIN_RULES §11): the only writer of ``course_materials`` and its files.

A material is a file or a link for one class (term, faculty, semester, subject). The class's
teachers add and change them until the term's timetable is out of use; an admin with
``manage_academics`` always can. Students see the materials of the classes they were in, and of
subjects they retake, once the term has started. Functions flush at most; the caller commits, and
deletes a file only after the commit (``delete_file``).
"""
from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple, Optional
from urllib.parse import urlsplit

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import aliased

from app.core.clock import app_today
from app.core.config import settings
from app.models import (
    ClassSchedule, CourseMaterial, Faculty, SemesterConfiguration, Student, Subject, SubjectRetake, Teacher, User,
)
from app.services.cohort_history import load_stays
from app.services.domain_errors import DomainError
from app.services.results import ClassKey, Viewer
from app.services.term_service import get_reporting_term, load_terms, teaching_term_ids

MAX_PER_CLASS = 200
MAX_URL = 2000
#: Types a course needs. Programs and web pages are left out: they could harm whoever opens them.
FILE_TYPES = ("pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "odt", "odp", "ods", "txt", "md", "csv",
              "png", "jpg", "jpeg", "gif", "webp", "mp3", "m4a", "mp4", "zip")
_KEY = (CourseMaterial.term_id, CourseMaterial.faculty_id, CourseMaterial.semester, CourseMaterial.subject_id)


class _Class(NamedTuple):
    key: ClassKey
    term: SemesterConfiguration
    faculty: Faculty
    subject: Subject
    can_edit: bool


def _error(code: str, message: str, http_status: int = 409, **details: Any) -> DomainError:
    return DomainError(code, message, http_status=http_status, details=details)


# ---------------------------------------------------------------------------- files


def _path(stored_name: str) -> Path:
    return Path(settings.upload_dir) / "materials" / stored_name[:2] / stored_name


def _clean_name(name: Optional[str]) -> str:
    """The file's own name without folders or characters that have no place in a name."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r'[\x00-\x1f\x7f<>:"|?*\u202a-\u202e\u2066-\u2069]', "", base).strip(" .")
    stem, dot, extension = base.rpartition(".")
    if not dot or not stem or extension.lower() not in FILE_TYPES:
        raise _error("file_type_not_allowed", f"This type of file can't be shared. Allowed: {', '.join(FILE_TYPES)}", 422)
    return f"{stem[:200]}.{extension.lower()}"


async def store_file(name: Optional[str], content: BinaryIO, size: int) -> dict[str, Any]:
    """Check and save an uploaded file; the columns that describe it."""
    file_name = _clean_name(name)
    if size <= 0:
        raise _error("empty_file", "This file is empty", 422)
    if size > settings.max_file_size:
        raise _error("file_too_large", f"The file is larger than {settings.max_file_size // 1048576} MB", 413)
    stored_name = uuid.uuid4().hex

    def write() -> None:
        path = _path(stored_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as target:
                shutil.copyfileobj(content, target)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    await asyncio.to_thread(write)
    return {"file_name": file_name, "stored_name": stored_name, "size_bytes": size}


async def delete_file(stored_name: Optional[str]) -> None:
    if stored_name:
        await asyncio.to_thread(_path(stored_name).unlink, missing_ok=True)


# ---------------------------------------------------------------------------- texts


def _title(value: Optional[str]) -> str:
    title = " ".join((value or "").split())
    if not title or len(title) > 200:
        raise _error("invalid_title", "Give it a title of at most 200 characters", 422)
    return title


def _link(value: Optional[str]) -> str:
    url = (value or "").strip()
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname) and not re.search(r"\s", url)
    except ValueError:
        valid = False
    if not valid or len(url) > MAX_URL:
        raise _error("invalid_link", "Enter a full web address that starts with https:// or http://", 422)
    return url


# ---------------------------------------------------------------------------- staff


async def _open_class(db, key: ClassKey, viewer: Viewer) -> _Class:
    """The class, if the viewer may see it."""
    teachers = set((await db.execute(
        select(ClassSchedule.teacher_id).where(*key.matches(ClassSchedule), ClassSchedule.is_active.isnot(False)).distinct()
    )).scalars())
    if not viewer.is_admin and (viewer.teacher_id is None or viewer.teacher_id not in teachers):
        raise _error("not_your_class", "You don't teach this class in that term", 403)
    if not teachers and (await db.execute(select(CourseMaterial.id).where(*key.matches(CourseMaterial)).limit(1))).first() is None:
        raise _error("class_not_found", "This class isn't in that term's timetable", 404)
    term, faculty, subject = [await db.get(model, i) for model, i in (
        (SemesterConfiguration, key.term_id), (Faculty, key.faculty_id), (Subject, key.subject_id))]
    can_edit = viewer.manages if viewer.is_admin else (
        term.end_date >= app_today() or term.id in await teaching_term_ids(db))
    return _Class(key, term, faculty, subject, can_edit)


async def _editable(db, key: ClassKey, viewer: Viewer) -> _Class:
    cls = await _open_class(db, key, viewer)
    if not cls.can_edit:
        raise _error("term_closed", f"{cls.term.semester_name} is over, so its materials can't be changed")
    return cls


async def _find(db, material_id: int) -> CourseMaterial:
    material = await db.get(CourseMaterial, material_id)
    if material is None:
        raise _error("material_not_found", "This material no longer exists", 404)
    return material


def _class_of(material: CourseMaterial) -> ClassKey:
    return ClassKey(*(getattr(material, field) for field in ClassKey._fields))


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
    cls = await _open_class(db, key, viewer)
    return {**key._asdict(), "term_name": cls.term.semester_name, "faculty_name": cls.faculty.name,
            "subject_name": cls.subject.name, "subject_code": cls.subject.code, "can_edit": cls.can_edit,
            "visible_from": cls.term.start_date.isoformat() if cls.term.start_date > app_today() else None,
            "file_types": list(FILE_TYPES), "max_file_size": settings.max_file_size,
            "materials": [_view(m, author) for m, author in await _materials(db, *key.matches(CourseMaterial))]}


async def check_can_add(db, key: ClassKey, viewer: Viewer) -> None:
    """Refuse before a file is stored."""
    await _editable(db, key, viewer)
    count = (await db.execute(select(func.count(CourseMaterial.id)).where(*key.matches(CourseMaterial)))).scalar_one()
    if count >= MAX_PER_CLASS:
        raise _error("too_many_materials", f"A class can have at most {MAX_PER_CLASS} materials. Delete some first")


def new_material(db, key: ClassKey, viewer: Viewer, *, title: Optional[str], description: Optional[str],
                 url: Optional[str] = None, file: Optional[dict[str, Any]] = None) -> CourseMaterial:
    """Add a link or a stored file. Call ``check_can_add`` first."""
    material = CourseMaterial(**key._asdict(), title=_title(title), description=(description or "").strip() or None,
                              created_by=viewer.user_id, **(file or {"url": _link(url)}))
    db.add(material)
    return material


async def change(db, material_id: int, viewer: Viewer, *, title: str, description: Optional[str], url: Optional[str]) -> None:
    """Correct the texts of a material, and the address of a link."""
    material = await _find(db, material_id)
    await _editable(db, _class_of(material), viewer)
    material.title = _title(title)
    material.description = (description or "").strip() or None
    if material.url is not None:
        material.url = _link(url)


async def remove(db, material_id: int, viewer: Viewer) -> Optional[str]:
    """Delete a material; returns the stored file to delete after the commit."""
    material = await _find(db, material_id)
    await _editable(db, _class_of(material), viewer)
    await db.delete(material)
    return material.stored_name


async def list_classes(db, viewer: Viewer, *, term_id: Optional[int], faculty_id: Optional[int], semester: Optional[int],
                       skip: int, limit: int) -> dict[str, Any]:
    """Classes of a term (default: current, else the last one) with how many materials they have."""
    terms = await load_terms(db)
    if term_id is None:
        term = await get_reporting_term(db) or next(iter(terms), None)
        term_id = term.id if term else None
    c, m = ClassSchedule, CourseMaterial
    same_class = lambda other: [getattr(other, f) == getattr(c, f) for f in ClassKey._fields]  # noqa: E731
    count = select(func.count(m.id)).where(*same_class(m)).correlate(c).scalar_subquery()
    where = [c.term_id == term_id, or_(c.is_active.isnot(False), select(m.id).where(*same_class(m)).correlate(c).exists())]
    if faculty_id is not None:
        where.append(c.faculty_id == faculty_id)
    if semester is not None:
        where.append(c.semester == semester)
    if not viewer.is_admin:
        mine = aliased(ClassSchedule)
        where.append(select(mine.id).where(*same_class(mine), mine.teacher_id == viewer.teacher_id,
                                           mine.is_active.isnot(False)).correlate(c).exists())
    base = (
        select(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.name.label("faculty_name"),
               Subject.name.label("subject_name"), Subject.code.label("subject_code"), count.label("materials"),
               func.array_remove(func.array_agg(Teacher.name.distinct()), None).label("teachers"))
        .join(Faculty, Faculty.id == c.faculty_id).join(Subject, Subject.id == c.subject_id)
        .outerjoin(Teacher, Teacher.id == c.teacher_id)
        .where(*where).group_by(c.term_id, c.faculty_id, c.semester, c.subject_id, Faculty.id, Subject.id)
    )
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await db.execute(base.order_by(Faculty.name, c.semester, Subject.name, c.subject_id, c.faculty_id)
                             .offset(skip).limit(limit))).mappings().all()
    return {"term_id": term_id, "terms": [{"id": t.id, "name": t.name} for t in reversed(terms)], "total": total,
            "classes": [dict(r) for r in rows]}


# ---------------------------------------------------------------------------- students


async def _student_classes(db, student: Student) -> tuple[list, set[tuple[int, int, int]], set[ClassKey]]:
    """Terms that have started, the (term, faculty, semester) the student was in, and the classes they retake."""
    today = app_today()
    terms = [t for t in await load_terms(db) if t.start_date <= today]
    if not terms:
        return [], set(), set()
    stays = (await load_stays(db, [student], Student.id == student.id, start=terms[0].start_date, end=today))[student.id]
    groups = {
        (t.id, s.faculty_id, s.semester) for t in terms for s in stays
        if (s.start is None or s.start <= min(t.end_date, today)) and (s.end is None or s.end >= t.start_date)}
    started = {t.id for t in terms}
    k = SubjectRetake
    retakes = {ClassKey(*row) for row in (await db.execute(
        select(k.term_id, k.faculty_id, k.semester, k.subject_id).where(k.student_id == student.id))).all()}
    return terms, groups, {r for r in retakes if r.term_id in started}


async def materials_of_student(db, student: Student, term_id: Optional[int]) -> dict[str, Any]:
    """The student's subjects of a term (default: the newest one they were in a class), with their materials."""
    terms, groups, retakes = await _student_classes(db, student)
    mine = {g[0] for g in groups} | {r.term_id for r in retakes}
    own_terms = [t for t in reversed(terms) if t.id in mine]
    if term_id is None and own_terms:
        term_id = own_terms[0].id
    answer = {"term_id": term_id, "terms": [{"id": t.id, "name": t.name} for t in own_terms], "subjects": []}
    if term_id not in mine:
        return {**answer, "term_id": None}

    here = [g for g in groups if g[0] == term_id]  # a handful at most: one class, or two after a move
    again = [r for r in retakes if r.term_id == term_id]

    def visible(model) -> Any:
        return or_(tuple_(model.term_id, model.faculty_id, model.semester).in_(here),
                   tuple_(model.term_id, model.faculty_id, model.semester, model.subject_id).in_([tuple(r) for r in again]))

    found: dict[ClassKey, list] = {}
    for material, author in await _materials(db, visible(CourseMaterial)):
        found.setdefault(_class_of(material), []).append(_view(material, author))
    c = ClassSchedule
    timetabled = {ClassKey(*row) for row in (await db.execute(
        select(c.term_id, c.faculty_id, c.semester, c.subject_id).where(visible(c), c.is_active.isnot(False)).distinct())).all()}
    keys = timetabled | set(found)
    names = {s.id: s for s in (await db.execute(
        select(Subject).where(Subject.id.in_({k.subject_id for k in keys})))).scalars()} if keys else {}
    answer["subjects"] = sorted(({
        **key._asdict(), "subject_name": names[key.subject_id].name, "subject_code": names[key.subject_id].code,
        "retake": key[:3] not in groups, "materials": found.get(key, []),
    } for key in keys), key=lambda s: (s["subject_name"], s["subject_id"], s["faculty_id"], s["semester"]))
    return answer


async def file_for(db, material_id: int, *, viewer: Optional[Viewer], student: Optional[Student]) -> tuple[Path, str]:
    """Where the file is and its name, if this person may open it."""
    material = await _find(db, material_id)
    key = _class_of(material)
    if student is not None:
        _, groups, retakes = await _student_classes(db, student)
        if key[:3] not in groups and key not in retakes:
            raise _error("material_not_found", "This material no longer exists", 404)
    else:
        await _open_class(db, key, viewer)
    if material.stored_name is None:
        raise _error("not_a_file", "This material is a link", 409)
    path = _path(material.stored_name)
    if not await asyncio.to_thread(path.is_file):
        raise _error("file_missing", "This file is missing on the server. Ask the teacher to upload it again", 404)
    return path, material.file_name
